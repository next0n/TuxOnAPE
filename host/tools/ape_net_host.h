/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_NET_HOST_H
#define APE_NET_HOST_H

#include <stddef.h>
#include <stdbool.h>
#include <stdint.h>
#include <sys/types.h>

#include <ape_net.h>

/** @ingroup ape_service_functions
 * Host-side pointers into one validated fixed-slot Ethernet arena. */
struct ape_net_host {
	/** Shared queue metadata and status. */
	volatile struct ape_net_shared *shared;
	/** A9-to-host transmit descriptors. */
	volatile struct ape_net_desc *tx_desc;
	/** Host-to-A9 receive descriptors. */
	volatile struct ape_net_desc *rx_desc;
	/** A9-to-host fixed-size frame slots. */
	volatile uint8_t *tx_buffers;
	/** Host-to-A9 fixed-size frame slots. */
	volatile uint8_t *rx_buffers;
};

/**
 * Clear and initialize both Ethernet queues for a new A9 generation.
 *
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @param generation Nonzero generation published to the A9.
 * @param mac Six-byte guest MAC address copied into shared metadata.
 * @return 0 on success, or -1 with errno set on invalid input.
 */
int ape_net_host_initialize(void *allocation, size_t allocation_size,
			    uint32_t generation, const uint8_t mac[6]);
/**
 * @ingroup ape_service_functions
 *
 * Validate and attach a host view without changing shared state.
 *
 * @param net Unattached host view to initialize.
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @return 0 on success, or -1 with errno set for invalid input or layout.
 */
int ape_net_host_attach(struct ape_net_host *net, void *allocation,
			size_t allocation_size);
/**
 * @ingroup ape_service_functions
 *
 * Consume at most one complete A9-to-host Ethernet frame.
 *
 * A malformed descriptor leaves its slot in place and fails the current
 * generation. A destination that is too short leaves the slot retryable.
 *
 * @param net Valid attached Ethernet view.
 * @param frame Destination frame buffer.
 * @param capacity Size of @p frame in bytes.
 * @return Positive frame length, zero when empty, or -1 with errno set.
 */
ssize_t ape_net_host_read(struct ape_net_host *net, void *frame,
			  size_t capacity);
/**
 * @ingroup ape_service_functions
 *
 * Publish one host-to-A9 Ethernet frame without blocking.
 *
 * @param net Valid attached Ethernet view.
 * @param frame Source frame buffer.
 * @param length Frame length in bytes.
 * @return 0 on success, or -1 with errno set to EAGAIN when full or another
 * error for invalid length or corrupt counters.
 */
int ape_net_host_write(struct ape_net_host *net, const void *frame,
		       size_t length);

/**
 * Publish host link or failure status with release ordering. FAILED persists
 * until shared generation initialization.
 *
 * @param net Valid attached Ethernet view.
 * @param status APE_NET_STATUS_* bits to publish.
 * @return 0 on success, or -1 with errno set on invalid input.
 */
int ape_net_host_set_status(struct ape_net_host *net, uint32_t status);

/**
 * @ingroup ape_service_functions
 *
 * Determine whether the host may enqueue another frame for the A9.
 *
 * The result includes guest readiness, guest failure state, queue capacity,
 * and counter-integrity validation.  Callers must not inspect shared ring
 * counters or status words directly.
 *
 * @param net Valid attached Ethernet view.
 * @param writable Receives true only when one frame can be enqueued.
 * @return 0 on success, or -1 with errno set to EOVERFLOW for corrupt queue
 * counters.
 */
int ape_net_host_rx_writable(struct ape_net_host *net, bool *writable);

/* Observe terminal failure of either endpoint in the attached generation. */
bool ape_net_host_failed(const struct ape_net_host *net);

#endif /* APE_NET_HOST_H */
