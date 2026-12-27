/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef _APE_CONTROL_H
#define _APE_CONTROL_H

#include <linux/types.h>

#define APE_CONTROL_OFFSET		0x00003000U
#define APE_CONTROL_REGION_SIZE		0x00001000U
#define APE_CONTROL_MAGIC		0x4150454cU /* "APEL" */
#define APE_CONTROL_VERSION		2U
#define APE_CONTROL_FEATURE_LIFECYCLE	(1U << 0)

/** @addtogroup shared_abi_lifecycle_contract
 * @{
 */

/** @brief Host-to-A9 lifecycle command values. */
enum ape_control_command {
	APE_CONTROL_COMMAND_NONE = 0,     /**< No command is pending. */
	APE_CONTROL_COMMAND_POWEROFF = 1, /**< Request orderly guest poweroff. */
	APE_CONTROL_COMMAND_RESTART = 2,  /**< Request orderly guest restart. */
};

/** @brief A9-published lifecycle states. */
enum ape_control_state {
	APE_CONTROL_STATE_OFFLINE = 0, /**< Guest endpoint is not ready. */
	APE_CONTROL_STATE_READY = 1,  /**< Guest endpoint accepts commands. */
	APE_CONTROL_STATE_POWEROFF = 2, /**< Guest is completing poweroff. */
	APE_CONTROL_STATE_RESTART = 3, /**< Guest requests an in-place reset. */
	APE_CONTROL_STATE_FAILED = 0x80000000U, /**< Command processing failed. */
};

/**
 * @brief Sequenced host command and guest lifecycle state channel.
 *
 * All fields are native little-endian. The host publishes command before
 * sequence; the guest publishes state, acknowledged_sequence, and error
 * between odd and even event_sequence stores. Each independently written domain has its own cache
 * line. Sequence zero is reserved for an uninitialized domain.
 */
struct ape_control_shared {
	/* Host initializes this immutable cache line before releasing the A9. */
	__u32 magic;       /**< Must equal APE_CONTROL_MAGIC. */
	__u32 version;     /**< Must equal APE_CONTROL_VERSION. */
	__u32 header_size; /**< Size of this header in bytes. */
	__u32 region_size; /**< Total control-region size in bytes. */
	__u32 features;    /**< Negotiated APE_CONTROL_FEATURE_* bits. */
	__u32 generation;  /**< A9 lifetime selected by the host. */
	__u32 reserved_config[10]; /**< Must be zero; completes host config line. */

	/* Host writes this cache line. */
	__u32 command;  /**< One enum ape_control_command value. */
	__u32 sequence; /**< Nonzero command publication sequence. */
	__u32 reserved_host[14]; /**< Must be zero; isolates host-written state. */

	/* Guest writes this cache line. */
	__u32 state; /**< One enum ape_control_state value. */
	__u32 event_sequence; /**< Odd during publication, even when committed. */
	__u32 acknowledged_sequence; /**< Sequence acknowledged by this event, or zero for an unsolicited event. */
	__u32 error; /**< Zero or a positive guest error code for the last event. */
	__u32 reserved_guest[12]; /**< Must be zero; isolates guest-written state. */
};

/** @} */

#endif /* _APE_CONTROL_H */
