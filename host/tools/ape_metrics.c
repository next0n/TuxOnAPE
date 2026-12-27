// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <inttypes.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include <ape_net.h>
#include "ape_ring.h"
#include "ape_device.h"
#include "ape_linux.h"
#include "ape_metrics.h"
#include "ape_record.h"
#include "ape_console_host.h"
#include "ape_net_host.h"

#define LOAD32(field) __atomic_load_n(&(field), __ATOMIC_ACQUIRE)

static uint32_t pending(uint32_t producer, uint32_t consumer, uint64_t *state)
{
	uint32_t used;

	if (!ape_ring_occupancy(producer, consumer, APE_LINUX_CONSOLE_RING_SIZE, &used)) {
		*state = APE_METRIC_INVALID;
		return 0;
	}
	*state = APE_METRIC_VALID;
	return used;
}

int ape_metrics_collect(struct ape_runtime_metrics *metrics,
			const struct ape_device_activity *activity,
			const struct ape_linux_info *info, void *mapping,
			size_t mapping_size, uint32_t generation)
{
	const volatile struct ape_linux_console_shared *console;
	const volatile struct ape_net_shared *net;
	struct ape_console_host console_view;
	struct ape_net_host net_view;
	uint32_t producer;
	uint32_t consumer;

	if (!metrics || !activity || !info || !mapping ||
	    mapping_size < APE_NET_OFFSET + sizeof(*net)) {
		errno = EINVAL;
		return -1;
	}
	memset(metrics, 0, sizeof(*metrics));
	metrics->generation = generation;
	metrics->boots = activity->boots;
	metrics->resets = activity->resets;
	metrics->doorbell_requests = activity->doorbell_requests;
	metrics->doorbell_coalesced = activity->doorbell_coalesced;
	metrics->event_snapshots = activity->event_snapshots;
	metrics->mailbox_events = activity->mailbox_events;
	metrics->clock_ape_hz = info->clock_rate_hz[APE_LINUX_CLOCK_APE];
	metrics->clock_a9_hz =
		info->clock_rate_hz[APE_LINUX_CLOCK_ADSP_CPU_ABUS];
	metrics->clock_timer_hz = info->timer_rate_hz;
	metrics->clock_emc_hz = info->emc_rate_hz;

	if (!ape_console_host_attach(&console_view, mapping, mapping_size)) {
		console = console_view.shared;
		producer = LOAD32(console->tx_producer);
		consumer = LOAD32(console->tx_consumer);
		metrics->console_tx_bytes = producer;
		metrics->console_tx_pending = pending(producer, consumer,
						     &metrics->console_tx_pending_state);
		metrics->console_tx_dropped = LOAD32(console->tx_dropped);
		producer = LOAD32(console->rx_producer);
		consumer = LOAD32(console->rx_consumer);
		metrics->console_rx_bytes = producer;
		metrics->console_rx_pending = pending(producer, consumer,
						     &metrics->console_rx_pending_state);
		metrics->console_rx_dropped = LOAD32(console->rx_dropped);
	} else if (errno != ENODATA) {
		metrics->console_tx_pending_state = APE_METRIC_INVALID;
		metrics->console_rx_pending_state = APE_METRIC_INVALID;
	}

	net = (const void *)((const uint8_t *)mapping + APE_NET_OFFSET);
	if (!LOAD32(net->magic))
		return 0;
	if (ape_net_host_attach(&net_view, mapping, mapping_size)) {
		metrics->net_counters_state = APE_METRIC_INVALID;
	} else if (LOAD32(net->generation) == generation) {
		metrics->net_counters_state = APE_METRIC_VALID;
		metrics->net_tx_packets = LOAD32(net->tx_consumer.packets);
		metrics->net_tx_bytes = LOAD32(net->tx_consumer.bytes);
		metrics->net_tx_errors = LOAD32(net->tx_consumer.errors);
		metrics->net_rx_packets = LOAD32(net->rx_producer.packets);
		metrics->net_rx_bytes = LOAD32(net->rx_producer.bytes);
		metrics->net_rx_errors = LOAD32(net->rx_producer.errors);
	}
	return 0;
}

int ape_metrics_publish(const char *path,
			const struct ape_runtime_metrics *metrics)
{
	char temporary[PATH_MAX];
	int fd;
	int saved_errno = 0;

	if (!path)
		return 0;
	if (!*path || !metrics) {
		errno = EINVAL;
		return -1;
	}
	fd = ape_record_open(path, temporary);
	if (fd < 0)
		return -1;
#define WRITE_METRIC(name) \
	do { if (!saved_errno && dprintf(fd, #name "=%" PRIu64 "\n", metrics->name) < 0) \
		saved_errno = errno; } while (0)
	if (dprintf(fd, "version=1\n") < 0)
		saved_errno = errno;
	WRITE_METRIC(generation);
	WRITE_METRIC(lifecycle_ready);
	WRITE_METRIC(boots);
	WRITE_METRIC(resets);
	WRITE_METRIC(doorbell_requests);
	WRITE_METRIC(doorbell_coalesced);
	WRITE_METRIC(event_snapshots);
	WRITE_METRIC(mailbox_events);
	WRITE_METRIC(console_tx_bytes);
	WRITE_METRIC(console_tx_pending);
	WRITE_METRIC(console_tx_pending_state);
	WRITE_METRIC(console_tx_dropped);
	WRITE_METRIC(console_rx_bytes);
	WRITE_METRIC(console_rx_pending);
	WRITE_METRIC(console_rx_pending_state);
	WRITE_METRIC(console_rx_dropped);
	WRITE_METRIC(net_tx_packets);
	WRITE_METRIC(net_tx_bytes);
	WRITE_METRIC(net_tx_errors);
	WRITE_METRIC(net_rx_packets);
	WRITE_METRIC(net_rx_bytes);
	WRITE_METRIC(net_rx_errors);
	WRITE_METRIC(net_counters_state);
	WRITE_METRIC(clock_ape_hz);
	WRITE_METRIC(clock_a9_hz);
	WRITE_METRIC(clock_timer_hz);
	WRITE_METRIC(clock_emc_hz);
#undef WRITE_METRIC
	return ape_record_finish(path, temporary, fd, saved_errno, false);
}
