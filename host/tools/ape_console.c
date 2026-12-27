// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include "ape_ring.h"
#include "ape_console_host.h"
#include <ape_linux.h>

_Static_assert(sizeof(struct ape_linux_console_shared) ==
	       APE_LINUX_CONSOLE_HEADER_SIZE,
	       "console shared header size mismatch");

static int fail_with(int error)
{
	errno = error;
	return -1;
}

/**
 * @ingroup ape_service_functions
 *
 * Invalidate the monitor-owned publication markers and boot descriptor
 * identity before preparing another image while reset is asserted.
 *
 * @param mapping Host mapping of the A9 allocation.
 * @param size Size of the mapped allocation. Markers out of bounds are skipped.
 */
void ape_monitor_invalidate(void *mapping, uint64_t size)
{
	static const uint32_t offsets[] = {
		APE_LINUX_CONSOLE_OFFSET, APE_LINUX_BOOT_DESC_OFFSET,
		APE_LINUX_CRASH_OFFSET,
	};
	size_t i;

	for (i = 0; mapping && i < sizeof(offsets) / sizeof(offsets[0]); i++) {
		if (size >= offsets[i] + sizeof(uint32_t))
			*(uint32_t *)((uint8_t *)mapping + offsets[i]) = 0;
	}
	if (mapping && size >= APE_LINUX_CONSOLE_OFFSET +
	    sizeof(struct ape_linux_console_shared)) {
		struct ape_linux_console_shared *console =
			(void *)((uint8_t *)mapping + APE_LINUX_CONSOLE_OFFSET);

		console->flags = 0;
	}
}

/**
 * @ingroup ape_service_functions
 *
 * Acquire the published reset-stage exception record and validate its format.
 *
 * @param record Readable, complete exception record in the current boot mapping.
 * @return true if the published magic, version, and exception class are valid.
 * A false result leaves the register payload unavailable to the caller.
 */
bool ape_monitor_exception_valid(const volatile struct ape_linux_crash_record *record)
{
	return __atomic_load_n(&record->magic, __ATOMIC_ACQUIRE) == APE_LINUX_CRASH_MAGIC &&
	       record->version == APE_LINUX_CRASH_VERSION &&
	       record->exception >= APE_LINUX_EXCEPTION_UNDEFINED &&
	       record->exception <= APE_LINUX_EXCEPTION_FIQ;
}

/**
 * @ingroup ape_service_functions
 *
 * Check whether the monitor committed a descriptor validation failure.
 *
 * @param descriptor Readable, complete descriptor in the current boot mapping.
 * @return true if the acquired state is ERROR and the descriptor magic,
 * version, size, and validation reason are valid.
 */
bool ape_monitor_boot_rejected(const volatile struct ape_linux_boot_desc *descriptor)
{
	return __atomic_load_n(&descriptor->state, __ATOMIC_ACQUIRE) == APE_LINUX_BOOT_ERROR &&
	       descriptor->magic == APE_LINUX_BOOT_MAGIC &&
	       descriptor->version == APE_LINUX_BOOT_VERSION &&
	       descriptor->header_size == sizeof(*descriptor) &&
	       descriptor->error >= APE_LINUX_BOOT_ERROR_HEADER &&
	       descriptor->error <= APE_LINUX_BOOT_ERROR_DTB;
}

int ape_console_host_attach(struct ape_console_host *console,
			    void *allocation, uint64_t allocation_size)
{
	volatile struct ape_linux_console_shared *shared;
	if (!console)
		return fail_with(EINVAL);
	console->shared = NULL;
	if (!allocation ||
	    allocation_size < APE_LINUX_CONSOLE_OFFSET +
			      APE_LINUX_CONSOLE_RX_OFFSET +
			      APE_LINUX_CONSOLE_RING_SIZE)
		return fail_with(EINVAL);
	shared = allocation + APE_LINUX_CONSOLE_OFFSET;
	if (!(__atomic_load_n(&shared->flags, __ATOMIC_ACQUIRE) &
	      APE_LINUX_CONSOLE_FLAG_READY))
		return fail_with(ENODATA);
	if (shared->magic != APE_LINUX_CONSOLE_MAGIC ||
	    shared->version != APE_LINUX_CONSOLE_VERSION ||
	    shared->header_size != sizeof(*shared) ||
	    shared->tx_offset != APE_LINUX_CONSOLE_TX_OFFSET ||
	    shared->rx_offset != APE_LINUX_CONSOLE_RX_OFFSET ||
	    shared->tx_size != APE_LINUX_CONSOLE_RING_SIZE ||
	    shared->rx_size != APE_LINUX_CONSOLE_RING_SIZE)
		return fail_with(EPROTO);
	console->shared = shared;
	return 0;
}

ssize_t ape_console_host_read(struct ape_console_host *console,
			      uint8_t *buffer, size_t capacity)
{
	volatile struct ape_linux_console_shared *shared;
	volatile uint8_t *ring;
	uint32_t producer;
	uint32_t consumer;
	uint32_t used;
	size_t count;
	size_t i;

	if (!console || !console->shared || (!buffer && capacity))
		return fail_with(EINVAL);
	shared = console->shared;
	ring = (volatile uint8_t *)shared + APE_LINUX_CONSOLE_RX_OFFSET;
	producer = __atomic_load_n(&shared->rx_producer, __ATOMIC_ACQUIRE);
	consumer = shared->rx_consumer;
	if (!ape_ring_occupancy(producer, consumer, APE_LINUX_CONSOLE_RING_SIZE, &used))
		return fail_with(EPROTO);
	count = used;
	if (count > capacity)
		count = capacity;
	for (i = 0; i < count; i++)
		buffer[i] = ring[(consumer + i) & (APE_LINUX_CONSOLE_RING_SIZE - 1)];
	__atomic_store_n(&shared->rx_consumer, consumer + count,
			 __ATOMIC_RELEASE);
	return count;
}

ssize_t ape_console_host_write(struct ape_console_host *console,
			       const uint8_t *buffer, size_t count)
{
	volatile struct ape_linux_console_shared *shared;
	volatile uint8_t *ring;
	uint32_t producer;
	uint32_t consumer;
	uint32_t used;
	size_t available;
	size_t i;

	if (!console || !console->shared || (!buffer && count))
		return fail_with(EINVAL);
	shared = console->shared;
	ring = (volatile uint8_t *)shared + APE_LINUX_CONSOLE_TX_OFFSET;
	producer = shared->tx_producer;
	consumer = __atomic_load_n(&shared->tx_consumer, __ATOMIC_ACQUIRE);
	if (!ape_ring_occupancy(producer, consumer, APE_LINUX_CONSOLE_RING_SIZE, &used))
		return fail_with(EPROTO);
	available = APE_LINUX_CONSOLE_RING_SIZE - used;
	if (count > available)
		count = available;
	for (i = 0; i < count; i++)
		ring[(producer + i) & (APE_LINUX_CONSOLE_RING_SIZE - 1)] = buffer[i];
	__atomic_store_n(&shared->tx_producer, producer + count,
			 __ATOMIC_RELEASE);
	return count;
}

int ape_console_host_tx_available(const struct ape_console_host *console,
				  size_t *available)
{
	volatile struct ape_linux_console_shared *shared;
	uint32_t producer;
	uint32_t consumer;
	uint32_t used;

	if (!console || !console->shared || !available)
		return fail_with(EINVAL);
	shared = console->shared;
	producer = __atomic_load_n(&shared->tx_producer, __ATOMIC_ACQUIRE);
	consumer = __atomic_load_n(&shared->tx_consumer, __ATOMIC_ACQUIRE);
	if (!ape_ring_occupancy(producer, consumer, APE_LINUX_CONSOLE_RING_SIZE, &used))
		return fail_with(EPROTO);
	*available = APE_LINUX_CONSOLE_RING_SIZE - used;
	return 0;
}

int ape_console_host_tx_empty(const struct ape_console_host *console,
			      bool *empty)
{
	size_t available;
	int ret;

	if (!empty)
		return fail_with(EINVAL);
	ret = ape_console_host_tx_available(console, &available);
	if (ret)
		return ret;
	*empty = available == APE_LINUX_CONSOLE_RING_SIZE;
	return 0;
}

bool ape_console_host_irq_ready(const struct ape_console_host *console)
{
	return console && console->shared &&
		(__atomic_load_n(&console->shared->flags, __ATOMIC_ACQUIRE) &
		 APE_LINUX_CONSOLE_FLAG_IRQ_READY);
}
