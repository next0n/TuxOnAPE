/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_SERVICES_HOST_H
#define APE_SERVICES_HOST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#include <ape_services.h>

/** @ingroup ape_service_functions
 * Host attachment to the A9 time and entropy services page. */
struct ape_services_host {
	/** Validated shared services header. */
	volatile struct ape_services_shared *shared;
	/** Entropy ring inside the shared services region. */
	volatile uint8_t *entropy;
};

/**
 * Initialize time and entropy services for a new A9 generation.
 *
 * The function publishes an initial clock snapshot and fills the entropy ring
 * before returning. A failure invalidates the shared magic value.
 *
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @param generation Nonzero generation published to the A9.
 * @return 0 on success, or -1 with errno set on failure.
 */
int ape_services_host_initialize(void *allocation, size_t allocation_size,
				 uint32_t generation);
/**
 * Validate and attach a host view to an initialized services page.
 *
 * @param services Unattached host view to initialize.
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @return 0 on success, or -1 with errno set to EINVAL or EPROTO.
 */
int ape_services_host_attach(struct ape_services_host *services,
			     void *allocation, size_t allocation_size);
/**
 * @ingroup ape_service_functions
 *
 * Publish coherent realtime and monotonic host-clock snapshots.
 *
 * Odd/even sequence publication prevents the A9 from accepting a torn
 * multi-field update.
 *
 * @param services Attached services page for the current generation.
 * @return 0 on success, or -1 on invalid state or clock failure.
 */
int ape_services_host_update_time(struct ape_services_host *services);
/**
 * @ingroup ape_service_functions
 *
 * Fill all entropy-ring space made available by A9 consumption.
 *
 * Bytes are obtained with getrandom(), copied before release publication of
 * the producer index, and never overwrite unconsumed data.
 *
 * @param services Attached services page for the current generation.
 * @param published Optional result set true when at least one byte was added.
 * @return 0 on success, or -1 on malformed counters or host random failure.
 */
int ape_services_host_refill_entropy(struct ape_services_host *services,
				     bool *published);

#endif
