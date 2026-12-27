/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_CONTROL_HOST_H
#define APE_CONTROL_HOST_H

#include <stddef.h>
#include <stdint.h>

#include <ape_control.h>

/** @ingroup ape_service_functions
 * Host attachment to the shared lifecycle-control page. */
struct ape_control_host {
	/** Shared header inside the caller-owned A9 allocation mapping. */
	volatile struct ape_control_shared *shared;
};

/** @ingroup ape_service_functions
 * Coherent guest-owned lifecycle state observed by the host. */
struct ape_control_snapshot {
	/** Current A9 lifecycle state. */
	uint32_t state;
	/** Sequence protecting the guest-owned fields in this snapshot. */
	uint32_t event_sequence;
	/** Last host command sequence acknowledged by the A9. */
	uint32_t acknowledged_sequence;
	/** Guest-reported lifecycle error code. */
	uint32_t error;
};

/**
 * Clear and initialize lifecycle state for a new guest generation.
 *
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @param generation Nonzero generation published to the A9.
 * @return 0 on success, or -1 with errno set on invalid input.
 */
int ape_control_host_initialize(void *allocation, size_t allocation_size,
				uint32_t generation);
/**
 * Validate and attach a host view to an initialized lifecycle page.
 *
 * @param control Unattached host view to initialize.
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @return 0 on success, or -1 with errno set to EINVAL or EPROTO.
 */
int ape_control_host_attach(struct ape_control_host *control, void *allocation,
			    size_t allocation_size);
/**
 * @ingroup ape_service_functions
 *
 * Publish one sequenced poweroff or restart request to the A9.
 *
 * @param control Attached lifecycle page.
 * @param command APE_CONTROL_COMMAND_POWEROFF or APE_CONTROL_COMMAND_RESTART.
 * @param sequence Optional destination for the newly published sequence.
 * @return 0 on success, or -1 with errno set on invalid input.
 */
int ape_control_host_request(struct ape_control_host *control,
			     uint32_t command, uint32_t *sequence);
/**
 * @ingroup ape_service_functions
 *
 * Read a coherent snapshot of the guest-owned lifecycle fields.
 *
 * @param control Valid attached lifecycle page.
 * @param snapshot Destination for the coherent state snapshot. Zeroed if a
 * publication is in progress or changes during the read.
 */
void ape_control_host_snapshot(const struct ape_control_host *control,
			       struct ape_control_snapshot *snapshot);

#endif /* APE_CONTROL_HOST_H */
