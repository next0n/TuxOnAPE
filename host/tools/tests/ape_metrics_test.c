// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include <ape_net.h>
#include "ape_device.h"
#include "ape_linux.h"
#include "ape_metrics.h"
#include "ape_net_host.h"

static int fail(const char *message)
{
	fprintf(stderr, "ape-metrics-selftest: %s\n", message);
	return EXIT_FAILURE;
}

int main(void)
{
	char directory[] = "/tmp/ape-metrics-test.XXXXXX";
	char path[sizeof(directory) + 16];
	char record[2048];
	struct ape_runtime_metrics metrics = {
		.generation = 3,
		.lifecycle_ready = 1,
		.boots = 3,
		.resets = 2,
		.mailbox_events = 17,
		.console_rx_bytes = 4096,
		.console_rx_pending_state = APE_METRIC_VALID,
		.console_tx_pending_state = APE_METRIC_INVALID,
		.net_tx_packets = 23,
		.clock_a9_hz = 844800000,
	};
	struct ape_runtime_metrics collected;
	struct ape_device_activity activity = {
		.boots = 3,
		.resets = 2,
		.mailbox_events = 17,
	};
	struct ape_linux_info info = { 0 };
	struct ape_linux_console_shared *console;
	struct ape_net_shared *net;
	unsigned char *mapping;
	const uint8_t mac[6] = { 2, 0, 0, 0, 0, 1 };
	const size_t size = APE_NET_OFFSET + APE_NET_REGION_SIZE;
	FILE *stream;
	size_t length;

	if (!mkdtemp(directory))
		return fail("cannot create temporary directory");
	mapping = calloc(1, size);
	if (!mapping)
		return fail("cannot allocate simulated shared memory");
	console = (void *)(mapping + APE_LINUX_CONSOLE_OFFSET);
	console->magic = APE_LINUX_CONSOLE_MAGIC;
	console->version = APE_LINUX_CONSOLE_VERSION;
	console->header_size = sizeof(*console);
	console->flags = APE_LINUX_CONSOLE_FLAG_READY;
	console->tx_offset = APE_LINUX_CONSOLE_TX_OFFSET;
	console->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
	console->tx_size = APE_LINUX_CONSOLE_RING_SIZE;
	console->rx_size = APE_LINUX_CONSOLE_RING_SIZE;
	console->tx_producer = 150;
	console->tx_consumer = 100;
	console->tx_dropped = 4;
	console->rx_producer = 900;
	console->rx_consumer = 800;
	net = (void *)(mapping + APE_NET_OFFSET);
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.net_counters_state != APE_METRIC_UNAVAILABLE)
		return fail("unpublished Ethernet counters were marked valid");
	if (ape_net_host_initialize(mapping, size, 3, mac))
		return fail("cannot initialize Ethernet layout");
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.net_tx_packets || collected.net_counters_state != APE_METRIC_VALID)
		return fail("zero Ethernet counters were not marked valid");
	net->tx_consumer.packets = 23;
	net->tx_consumer.bytes = 4096;
	net->tx_consumer.errors = 2;
	net->rx_producer.packets = 29;
	net->rx_producer.bytes = 8192;
	net->rx_producer.errors = 5;
	info.clock_rate_hz[APE_LINUX_CLOCK_ADSP_CPU_ABUS] = 844800000;
	if (ape_metrics_collect(&collected, &activity, &info, mapping,
				APE_NET_OFFSET + APE_NET_REGION_SIZE, 3) ||
	    collected.console_tx_pending != 50 ||
	    collected.console_tx_pending_state != APE_METRIC_VALID ||
	    collected.console_rx_pending != 100 ||
	    collected.console_rx_pending_state != APE_METRIC_VALID ||
	    collected.net_counters_state != APE_METRIC_VALID ||
	    collected.console_tx_dropped != 4 ||
	    collected.net_tx_packets != 23 || collected.net_tx_bytes != 4096 ||
	    collected.net_tx_errors != 2 || collected.net_rx_packets != 29 ||
	    collected.net_rx_bytes != 8192 || collected.net_rx_errors != 5 ||
	    collected.console_tx_bytes != 150 || collected.console_rx_bytes != 900 ||
	    collected.generation != 3 || collected.boots != 3 ||
	    collected.clock_a9_hz != 844800000)
		return fail("shared counter snapshot is incorrect");
	console->rx_consumer = console->rx_producer;
	console->tx_consumer = console->tx_producer + 1;
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.console_rx_pending || collected.console_tx_pending ||
	    collected.console_rx_pending_state != APE_METRIC_VALID ||
	    collected.console_tx_pending_state != APE_METRIC_INVALID)
		return fail("empty and out-of-range console distances were conflated");
	console->flags = 0;
	net->generation = 2;
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.console_rx_bytes || collected.net_tx_packets || collected.boots != 3 ||
	    collected.console_rx_pending_state != APE_METRIC_UNAVAILABLE ||
	    collected.net_counters_state != APE_METRIC_UNAVAILABLE)
		return fail("unpublished console or stale Ethernet counters escaped");
	console->flags = APE_LINUX_CONSOLE_FLAG_READY;
	console->rx_offset++;
	net->generation = 3;
	net->tx_desc_offset++;
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.console_tx_bytes || collected.net_rx_packets ||
	    collected.console_tx_pending_state != APE_METRIC_INVALID ||
	    collected.net_counters_state != APE_METRIC_INVALID)
		return fail("malformed layouts were accepted");
	console->rx_offset--;
	net->tx_desc_offset--;
	console->version++;
	net->version++;
	if (ape_metrics_collect(&collected, &activity, &info, mapping, size, 3) ||
	    collected.console_tx_bytes || collected.net_rx_packets)
		return fail("incompatible layouts were accepted");

	snprintf(path, sizeof(path), "%s/metrics", directory);
	if (ape_metrics_publish(path, &metrics))
		return fail("cannot publish metrics");
	stream = fopen(path, "r");
	if (!stream)
		return fail("cannot read metrics");
	length = fread(record, 1, sizeof(record) - 1, stream);
	record[length] = '\0';
	fclose(stream);
	if (!strstr(record, "version=1\n") ||
	    !strstr(record, "generation=3\n") ||
	    !strstr(record, "lifecycle_ready=1\n") ||
	    !strstr(record, "mailbox_events=17\n") ||
	    !strstr(record, "console_rx_bytes=4096\n") ||
	    !strstr(record, "console_rx_pending_state=1\n") ||
	    !strstr(record, "console_tx_pending_state=2\n") ||
	    !strstr(record, "net_counters_state=0\n") ||
	    !strstr(record, "net_tx_packets=23\n") ||
	    !strstr(record, "clock_a9_hz=844800000\n"))
		return fail("published record is incomplete");
	errno = 0;
	if (!ape_metrics_publish("", &metrics) || errno != EINVAL)
		return fail("invalid path was accepted");
	unlink(path);
	rmdir(directory);
	free(mapping);
	puts("ape-metrics-selftest: passed");
	return EXIT_SUCCESS;
}
