/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_CRASH_HOST_H
#define APE_CRASH_HOST_H

#include <stddef.h>
#include <stdint.h>

#include <ape_crash.h>

/** @ingroup ape_service_functions
 * Host attachment and duplicate-suppression state for crash records. */
struct ape_crash_host {
	/** Shared crash header in the A9 allocation. */
	volatile struct ape_crash_shared *shared;
	/** Base of the complete shared crash region. */
	volatile uint8_t *region;
	/** Generation accepted when this view was attached. */
	uint32_t generation;
	/** Last stable crash sequence returned to the caller. */
	uint32_t last_sequence;
};

/** @ingroup ape_service_functions
 * Private host copy of a stable crash record and its variable payloads. */
struct ape_crash_snapshot {
	/** Validated fixed header copied from shared memory. */
	struct ape_crash_shared header;
	/** NUL-terminated crash description. */
	char description[APE_CRASH_DESCRIPTION_SIZE + 1];
	/** NUL-terminated captured kernel log. */
	char log[APE_CRASH_LOG_SIZE + 1];
};

/**
 * Clear and initialize the crash region for a new guest generation.
 *
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @param generation Nonzero generation published to the A9.
 * @return 0 on success, or -1 with errno set on invalid input.
 */
int ape_crash_host_initialize(void *allocation, size_t allocation_size,
			      uint32_t generation);
/**
 * Validate and attach duplicate-tracking state to the crash region.
 *
 * @param crash Host view to initialize.
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @return 0 on success, or -1 with errno set to EINVAL or EPROTO.
 */
int ape_crash_host_attach(struct ape_crash_host *crash, void *allocation,
			  size_t allocation_size);
/**
 * @ingroup ape_service_functions
 *
 * Copy a stable, validated, previously unseen guest crash record.
 *
 * @param crash Attached crash view with duplicate-tracking state.
 * @param snapshot Destination for a stable private copy.
 * @return 1 for a new record, 0 when no new stable record exists, or -1 with
 * errno set on invalid input, corruption, or repeated concurrent updates.
 */
int ape_crash_host_snapshot(struct ape_crash_host *crash,
			    struct ape_crash_snapshot *snapshot);

#endif
