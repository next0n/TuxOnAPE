// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "ape_attach_test.h"
#include "ape_net_host.h"
#include "ape_net_cases.h"

static int fail(const char *message)
{
	fprintf(stderr, "ape-net-selftest: %s\n", message);
	return EXIT_FAILURE;
}

static bool failed_with(ssize_t result, int error)
{
	return result == -1 && errno == error;
}

int main(void)
{
	static const uint8_t mac[6] = { 0x02, 0x41, 0x50, 0x45, 0x00, 0x01 };
	struct ape_net_host net;
	struct ape_net_host rejected;
	volatile struct ape_net_desc *desc;
	uint8_t expected[APE_NET_BUFFER_SIZE];
	uint8_t actual[APE_NET_BUFFER_SIZE];
	uint8_t *memory;
	uint32_t i;
	ssize_t length;
	bool writable;

	memory = calloc(1, APE_NET_OFFSET + APE_NET_REGION_SIZE);
	if (!memory)
		return fail("allocation failed");
	if (ape_net_host_initialize(memory,
				    APE_NET_OFFSET + APE_NET_REGION_SIZE,
				    1, mac) ||
	    ape_net_host_attach(&net, memory,
				APE_NET_OFFSET + APE_NET_REGION_SIZE))
		return fail("initialization failed");
	if (ape_net_host_set_status(&net,
		APE_NET_STATUS_HOST_READY | APE_NET_STATUS_LINK_UP) ||
	    net.shared->host_status.value !=
		(APE_NET_STATUS_HOST_READY | APE_NET_STATUS_LINK_UP))
		return fail("host status publication failed");
	if (ape_net_host_rx_writable(&net, &writable) || writable)
		return fail("RX was writable before the guest became ready");
	net.shared->guest_status.value = APE_NET_STATUS_GUEST_READY;
	if (ape_net_host_rx_writable(&net, &writable) || !writable)
		return fail("empty RX ring was not writable");

	for (i = 0; i < sizeof(expected); i++)
		expected[i] = (uint8_t)(i * 37U);
	for (i = 0; i < APE_NET_QUEUE_SIZE; i++) {
		if (ape_net_host_write(&net, expected,
				       APE_NET_MAX_FRAME_SIZE))
			return fail("RX ring filled early");
	}
	if (!failed_with(ape_net_host_write(&net, expected, 64), EAGAIN))
		return fail("RX ring did not report full");
	if (ape_net_host_rx_writable(&net, &writable) || writable)
		return fail("full RX ring was reported writable");
	for (i = 0; i < APE_NET_QUEUE_SIZE; i++) {
		uint32_t slot = i & (APE_NET_QUEUE_SIZE - 1);

		desc = &net.rx_desc[slot];
		if (desc->sequence != i ||
		    desc->length != APE_NET_MAX_FRAME_SIZE ||
		    !(desc->flags & APE_NET_DESC_READY) ||
		    memcmp((const void *)(net.rx_buffers +
			   (size_t)slot * APE_NET_BUFFER_SIZE),
			   expected, APE_NET_MAX_FRAME_SIZE))
			return fail("RX descriptor mismatch");
		desc->flags = 0;
		__atomic_store_n(&net.shared->rx_consumer.value, i + 1,
				 __ATOMIC_RELEASE);
	}
	if (!failed_with(ape_net_host_write(&net, expected,
					    APE_NET_MAX_FRAME_SIZE + 1),
			 EMSGSIZE))
		return fail("oversized RX frame was accepted");

	for (i = 0; i < APE_NET_QUEUE_SIZE + 17; i++) {
		uint32_t produced = net.shared->tx_producer.value;
		uint32_t slot = produced & (APE_NET_QUEUE_SIZE - 1);

		memcpy((void *)(net.tx_buffers +
			(size_t)slot * APE_NET_BUFFER_SIZE), expected, 1514);
		desc = &net.tx_desc[slot];
		desc->length = 1514;
		desc->sequence = produced;
		desc->flags = APE_NET_DESC_READY;
		__atomic_store_n(&net.shared->tx_producer.value, produced + 1,
				 __ATOMIC_RELEASE);
		length = ape_net_host_read(&net, actual, sizeof(actual));
		if (length != 1514 || memcmp(actual, expected, length))
			return fail("TX wraparound mismatch");
	}

	if (!failed_with(ape_net_host_write(&net, expected, 13), EMSGSIZE))
		return fail("short RX frame was accepted");

	/* Counter corruption must stop queue processing without advancing it. */
	net.shared->tx_consumer.value = 1000;
	net.shared->tx_producer.value = 1000 + APE_NET_QUEUE_SIZE + 1;
	if (!failed_with(ape_net_host_read(&net, actual, sizeof(actual)),
			 EOVERFLOW) ||
	    net.shared->tx_consumer.value != 1000)
		return fail("corrupt TX counters did not fail closed");
	/* Reset starts a fresh generation before testing further faults. */
	if (ape_net_host_initialize(memory, APE_NET_OFFSET + APE_NET_REGION_SIZE, 2, mac))
		return fail("generation reset failed");
	net.shared->rx_producer.value = 2000;
	net.shared->rx_consumer.value = 2000 - APE_NET_QUEUE_SIZE;
	if (!failed_with(ape_net_host_write(&net, expected, 64), EAGAIN) ||
	    net.shared->rx_producer.value != 2000)
		return fail("RX full boundary was not preserved");
	net.shared->rx_consumer.value++;
	if (ape_net_host_write(&net, expected, 64) ||
	    net.shared->rx_producer.value != 2001)
		return fail("RX full-to-writable transition failed");
	net.shared->rx_consumer.value = net.shared->rx_producer.value + 1;
	if (!failed_with(ape_net_host_write(&net, expected, 64), EOVERFLOW) ||
	    net.shared->rx_producer.value != 2001)
		return fail("corrupt RX counters did not fail closed");
	if (ape_net_host_rx_writable(&net, &writable) || writable)
		return fail("corrupt RX counters were reported writable");
	net.shared->rx_consumer.value = net.shared->rx_producer.value;
	net.shared->guest_status.value = APE_NET_STATUS_GUEST_READY |
		APE_NET_STATUS_FAILED;
	if (ape_net_host_rx_writable(&net, &writable) || writable)
		return fail("failed guest was reported writable");
	net.shared->guest_status.value = APE_NET_STATUS_GUEST_READY;
	if (ape_net_host_set_status(&net, APE_NET_STATUS_FAILED) ||
	    ape_net_host_rx_writable(&net, &writable) || writable)
		return fail("failed host was reported writable");

	/* A malformed published slot remains owned by the producer until reset. */
	for (i = 0; i < sizeof(descriptor_cases) / sizeof(descriptor_cases[0]); i++) {
		uint32_t consumed = UINT32_MAX;

		if (ape_net_host_initialize(memory, APE_NET_OFFSET + APE_NET_REGION_SIZE,
					    i + 3, mac))
			return fail("generation reset failed");
		net.shared->tx_consumer.value = consumed;
		net.shared->tx_producer.value = 0;
		desc = &net.tx_desc[consumed & (APE_NET_QUEUE_SIZE - 1)];
		desc->sequence = consumed - descriptor_cases[i].previous_sequence;
		desc->flags = descriptor_cases[i].flags;
		desc->reserved = descriptor_cases[i].reserved;
		desc->length = descriptor_cases[i].length;
		length = ape_net_host_read(&net, actual, sizeof(actual));
		if (descriptor_cases[i].valid) {
			if (length != descriptor_cases[i].length ||
			    net.shared->tx_consumer.value ||
			    net.shared->tx_consumer.packets != 1 ||
			    net.shared->tx_consumer.bytes != descriptor_cases[i].length)
				return fail("valid descriptor did not wrap the consumer");
		} else if (!failed_with(length, EBADMSG) ||
			   net.shared->tx_consumer.value != consumed ||
			   net.shared->tx_consumer.errors != 1 ||
			   ape_net_host_set_status(&net, APE_NET_STATUS_HOST_READY) ||
			   net.shared->host_status.value != APE_NET_STATUS_FAILED ||
			   !failed_with(ape_net_host_read(&net, actual, sizeof(actual)), EPIPE)) {
			return fail("invalid descriptor did not fail the generation closed");
		}
	}

	/* Layout metadata is untrusted at attach time. */
	CHECK_CHANNEL_HEADER(net.shared,
		ape_net_host_attach(&rejected, memory,
			APE_NET_OFFSET + APE_NET_REGION_SIZE));
	net.shared->queue_size = APE_NET_QUEUE_SIZE + 1;
	if (!failed_with(ape_net_host_attach(&rejected, memory,
			APE_NET_OFFSET + APE_NET_REGION_SIZE), EPROTO))
		return fail("corrupt network layout was accepted");

	free(memory);
	puts("ape-net-selftest: passed");
	return EXIT_SUCCESS;
}
