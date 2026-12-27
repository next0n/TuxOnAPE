/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_METRICS_H
#define APE_METRICS_H

#include <stddef.h>
#include <stdint.h>

struct ape_device;
struct ape_device_activity;
struct ape_linux_info;

enum ape_metric_state {
	APE_METRIC_UNAVAILABLE = 0,
	APE_METRIC_VALID = 1,
	APE_METRIC_INVALID = 2,
};

/** @ingroup ape_service_functions
 * Snapshot published by the APE Service for unprivileged observation. */
struct ape_runtime_metrics {
	/** Current nonzero shared-memory generation. */
	uint64_t generation;
	/** Compatible guest lifecycle READY observed in this generation. */
	uint64_t lifecycle_ready;
	/** Successful A9 reset releases during this service lifetime. */
	uint64_t boots;
	/** A9 reset assertions during this service lifetime. */
	uint64_t resets;
	/** Host-to-A9 doorbells requested by the service. */
	uint64_t doorbell_requests;
	/** Doorbells safely coalesced while one was already pending. */
	uint64_t doorbell_coalesced;
	/** Retry-safe KMD event snapshots consumed by the service. */
	uint64_t event_snapshots;
	/** Event snapshots containing an A9 mailbox notification. */
	uint64_t mailbox_events;
	/** Bytes accepted into the host-to-A9 console ring. */
	uint64_t console_tx_bytes;
	/** Bytes pending in the host-to-A9 console ring. */
	uint64_t console_tx_pending;
	/** Observation state for console_tx_pending. */
	uint64_t console_tx_pending_state;
	/** Console input bytes deliberately discarded by the host. */
	uint64_t console_tx_dropped;
	/** Bytes published into the A9-to-host console ring. */
	uint64_t console_rx_bytes;
	/** Bytes pending in the A9-to-host console ring. */
	uint64_t console_rx_pending;
	/** Observation state for console_rx_pending. */
	uint64_t console_rx_pending_state;
	/** A9-to-host console bytes dropped by the guest. */
	uint64_t console_rx_dropped;
	/** Ethernet frames consumed by the host from the A9. */
	uint64_t net_tx_packets;
	/** Ethernet frame bytes consumed by the host from the A9. */
	uint64_t net_tx_bytes;
	/** Errors consuming A9 transmit slots. */
	uint64_t net_tx_errors;
	/** Ethernet frames published by the host to the A9. */
	uint64_t net_rx_packets;
	/** Ethernet frame bytes published by the host to the A9. */
	uint64_t net_rx_bytes;
	/** Errors publishing frames to the A9 receive ring. */
	uint64_t net_rx_errors;
	/** Observation state for all Ethernet counters. */
	uint64_t net_counters_state;
	/** Effective APE clock rate in hertz. */
	uint64_t clock_ape_hz;
	/** Effective A9 CPU clock rate in hertz. */
	uint64_t clock_a9_hz;
	/** Effective A9 global-timer input rate in hertz. */
	uint64_t clock_timer_hz;
	/** Effective EMC rate reported by the KMD in hertz. */
	uint64_t clock_emc_hz;
};

/**
 * @ingroup ape_service_functions
 *
 * Collect one snapshot from retained service and validated shared channels.
 * Unavailable counters retain zero for compatibility. State fields distinguish
 * this fallback from a valid zero or an invalid sampled value.
 *
 * @param metrics Destination cleared and filled on success.
 * @param activity Cumulative operations from the retained device object.
 * @param info Effective clock contract returned by the APE KMD.
 * @param mapping Base of the A9 shared-memory allocation. The collector does not modify it.
 * @param mapping_size Complete mapped allocation size in bytes.
 * @param generation Current nonzero shared generation.
 * @return 0 on success, or -1 with errno set for invalid input.
 */
int ape_metrics_collect(struct ape_runtime_metrics *metrics,
			const struct ape_device_activity *activity,
			const struct ape_linux_info *info, void *mapping,
			size_t mapping_size, uint32_t generation);

/**
 * @ingroup ape_service_functions
 *
 * Atomically publish a line-oriented, mode-0644 metrics record.
 *
 * @param path Destination path, or NULL to disable publication.
 * @param metrics Complete snapshot to publish.
 * @return 0 on success/disabled publication, or -1 with errno set.
 */
int ape_metrics_publish(const char *path,
			const struct ape_runtime_metrics *metrics);

#endif /* APE_METRICS_H */
