// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <limits.h>
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "ape_ring.h"
#include "ape_net_host.h"

_Static_assert(sizeof(struct ape_net_desc) == 16,
	       "APE net descriptor size mismatch");
_Static_assert(sizeof(struct ape_net_index) == 64,
	       "APE net index size mismatch");
_Static_assert(sizeof(struct ape_net_status) == 64,
	       "APE net status size mismatch");
_Static_assert(sizeof(struct ape_net_shared) == 448,
	       "APE net header size mismatch");

static bool range_valid(size_t allocation_size, uint32_t offset, size_t size)
{
	return offset <= allocation_size && size <= allocation_size - offset;
}

static bool power_of_two(uint32_t value)
{
	return value && !(value & (value - 1));
}

static uint32_t load_acquire(volatile uint32_t *value)
{
	return __atomic_load_n(value, __ATOMIC_ACQUIRE);
}

static void store_release(volatile uint32_t *value, uint32_t next)
{
	__atomic_store_n(value, next, __ATOMIC_RELEASE);
}

static int fail_with(int error)
{
	errno = error;
	return -1;
}

static int validate_layout(volatile struct ape_net_shared *shared,
			   size_t available)
{
	uint64_t ring_bytes;
	uint64_t buffer_bytes;

	if (load_acquire(&shared->magic) != APE_NET_MAGIC ||
	    shared->version != APE_NET_VERSION ||
	    shared->header_size != sizeof(*shared) ||
	    shared->region_size != APE_NET_REGION_SIZE ||
	    shared->features != APE_NET_FEATURE_FIXED_SLOTS ||
	    shared->mtu != APE_NET_MTU ||
	    shared->queue_size != APE_NET_QUEUE_SIZE ||
	    shared->buffer_size != APE_NET_BUFFER_SIZE ||
	    shared->tx_desc_offset != APE_NET_TX_DESC_OFFSET ||
	    shared->rx_desc_offset != APE_NET_RX_DESC_OFFSET ||
	    shared->tx_buffer_offset != APE_NET_TX_BUFFER_OFFSET ||
	    shared->rx_buffer_offset != APE_NET_RX_BUFFER_OFFSET ||
	    !power_of_two(shared->queue_size))
		return fail_with(EPROTO);

	ring_bytes = (uint64_t)shared->queue_size * sizeof(struct ape_net_desc);
	buffer_bytes = (uint64_t)shared->queue_size * shared->buffer_size;
	if (ring_bytes > SIZE_MAX || buffer_bytes > SIZE_MAX ||
	    !range_valid(available, shared->tx_desc_offset, ring_bytes) ||
	    !range_valid(available, shared->rx_desc_offset, ring_bytes) ||
	    !range_valid(available, shared->tx_buffer_offset, buffer_bytes) ||
	    !range_valid(available, shared->rx_buffer_offset, buffer_bytes))
		return fail_with(ERANGE);
	return 0;
}

int ape_net_host_initialize(void *allocation, size_t allocation_size,
			    uint32_t generation, const uint8_t mac[6])
{
	volatile struct ape_net_shared *shared;
	uint8_t *region;

	if (!allocation || !mac ||
	    !range_valid(allocation_size, APE_NET_OFFSET, APE_NET_REGION_SIZE))
		return fail_with(EINVAL);
	if (!generation)
		return fail_with(EINVAL);

	region = (uint8_t *)allocation + APE_NET_OFFSET;
	memset(region, 0, APE_NET_REGION_SIZE);
	shared = (volatile struct ape_net_shared *)region;
	shared->version = APE_NET_VERSION;
	shared->header_size = sizeof(*shared);
	shared->region_size = APE_NET_REGION_SIZE;
	shared->features = APE_NET_FEATURE_FIXED_SLOTS;
	shared->generation = generation;
	shared->mtu = APE_NET_MTU;
	shared->queue_size = APE_NET_QUEUE_SIZE;
	shared->buffer_size = APE_NET_BUFFER_SIZE;
	shared->tx_desc_offset = APE_NET_TX_DESC_OFFSET;
	shared->tx_buffer_offset = APE_NET_TX_BUFFER_OFFSET;
	shared->rx_desc_offset = APE_NET_RX_DESC_OFFSET;
	shared->rx_buffer_offset = APE_NET_RX_BUFFER_OFFSET;
	shared->mac_lo = (uint32_t)mac[0] | (uint32_t)mac[1] << 8 |
			 (uint32_t)mac[2] << 16 | (uint32_t)mac[3] << 24;
	shared->mac_hi = (uint32_t)mac[4] | (uint32_t)mac[5] << 8;
	shared->host_status.value = APE_NET_STATUS_HOST_READY;
	store_release(&shared->magic, APE_NET_MAGIC);
	return 0;
}

int ape_net_host_attach(struct ape_net_host *net, void *allocation,
			size_t allocation_size)
{
	volatile struct ape_net_shared *shared;
	uint8_t *region;
	int ret;

	if (!net || !allocation ||
	    !range_valid(allocation_size, APE_NET_OFFSET, APE_NET_REGION_SIZE))
		return fail_with(EINVAL);
	region = (uint8_t *)allocation + APE_NET_OFFSET;
	shared = (volatile struct ape_net_shared *)region;
	ret = validate_layout(shared, APE_NET_REGION_SIZE);
	if (ret)
		return ret;

	net->shared = shared;
	net->tx_desc = (volatile struct ape_net_desc *)
		(region + shared->tx_desc_offset);
	net->rx_desc = (volatile struct ape_net_desc *)
		(region + shared->rx_desc_offset);
	net->tx_buffers = region + shared->tx_buffer_offset;
	net->rx_buffers = region + shared->rx_buffer_offset;
	return 0;
}

bool ape_net_host_failed(const struct ape_net_host *net)
{
	return (load_acquire(&net->shared->host_status.value) |
		load_acquire(&net->shared->guest_status.value)) &
	       APE_NET_STATUS_FAILED;
}

static int protocol_failure(struct ape_net_host *net, int error)
{
	ape_net_host_set_status(net, APE_NET_STATUS_FAILED);
	return fail_with(error);
}

static bool descriptor_valid(uint32_t length, uint32_t sequence,
			     uint32_t flags, uint32_t reserved, uint32_t consumed)
{
	return length >= APE_NET_MIN_FRAME_SIZE && length <= APE_NET_MAX_FRAME_SIZE &&
	       sequence == consumed && flags == APE_NET_DESC_READY && !reserved;
}

ssize_t ape_net_host_read(struct ape_net_host *net, void *frame,
			  size_t capacity)
{
	volatile struct ape_net_index *producer = &net->shared->tx_producer;
	volatile struct ape_net_index *consumer = &net->shared->tx_consumer;
	uint32_t produced = load_acquire(&producer->value);
	uint32_t consumed = consumer->value;
	uint32_t used;
	volatile struct ape_net_desc *desc;
	uint32_t slot;
	uint32_t length;

	if (ape_net_host_failed(net))
		return fail_with(EPIPE);
	if (!ape_ring_occupancy(produced, consumed, APE_NET_QUEUE_SIZE, &used))
		return protocol_failure(net, EOVERFLOW);
	if (!used)
		return 0;
	slot = consumed & (APE_NET_QUEUE_SIZE - 1);
	desc = &net->tx_desc[slot];
	length = desc->length;
	if (!descriptor_valid(length, desc->sequence, desc->flags,
			      desc->reserved, consumed)) {
		consumer->errors++;
		return protocol_failure(net, EBADMSG);
	}
	if (length > capacity)
		return fail_with(EMSGSIZE);
	memcpy(frame, (const void *)(net->tx_buffers +
				      (size_t)slot * APE_NET_BUFFER_SIZE),
	       length);
	desc->flags = 0;
	consumer->packets++;
	consumer->bytes += length;
	store_release(&consumer->value, consumed + 1);
	return length;
}

int ape_net_host_write(struct ape_net_host *net, const void *frame,
		       size_t length)
{
	volatile struct ape_net_index *producer = &net->shared->rx_producer;
	volatile struct ape_net_index *consumer = &net->shared->rx_consumer;
	uint32_t produced = producer->value;
	uint32_t consumed = load_acquire(&consumer->value);
	uint32_t used;
	volatile struct ape_net_desc *desc;
	uint32_t slot;

	if (ape_net_host_failed(net))
		return fail_with(EPIPE);
	if (length < APE_NET_MIN_FRAME_SIZE || length > APE_NET_MAX_FRAME_SIZE)
		return fail_with(EMSGSIZE);
	if (!ape_ring_occupancy(produced, consumed, APE_NET_QUEUE_SIZE, &used))
		return protocol_failure(net, EOVERFLOW);
	if (used == APE_NET_QUEUE_SIZE)
		return fail_with(EAGAIN);
	slot = produced & (APE_NET_QUEUE_SIZE - 1);
	desc = &net->rx_desc[slot];
	memcpy((void *)(net->rx_buffers +
			(size_t)slot * APE_NET_BUFFER_SIZE), frame, length);
	desc->length = length;
	desc->sequence = produced;
	desc->reserved = 0;
	desc->flags = APE_NET_DESC_READY;
	producer->packets++;
	producer->bytes += length;
	store_release(&producer->value, produced + 1);
	return 0;
}

int ape_net_host_set_status(struct ape_net_host *net, uint32_t status)
{
	if (!net || !net->shared)
		return fail_with(EINVAL);
	if (load_acquire(&net->shared->host_status.value) & APE_NET_STATUS_FAILED)
		status = APE_NET_STATUS_FAILED;
	store_release(&net->shared->host_status.value, status);
	return 0;
}

int ape_net_host_rx_writable(struct ape_net_host *net, bool *writable)
{
	uint32_t guest_status;
	uint32_t produced;
	uint32_t consumed;
	uint32_t used;

	if (!net || !net->shared || !writable)
		return fail_with(EINVAL);
	guest_status = load_acquire(&net->shared->guest_status.value);
	produced = net->shared->rx_producer.value;
	consumed = load_acquire(&net->shared->rx_consumer.value);
	if (ape_net_host_failed(net)) {
		*writable = false;
		return 0;
	}
	if (!ape_ring_occupancy(produced, consumed, APE_NET_QUEUE_SIZE, &used))
		return protocol_failure(net, EOVERFLOW);
	*writable = (guest_status & APE_NET_STATUS_GUEST_READY) &&
		used < APE_NET_QUEUE_SIZE;
	return 0;
}
