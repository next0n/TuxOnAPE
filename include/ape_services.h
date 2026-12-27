/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_SERVICES_H
#define APE_SERVICES_H

#include <linux/types.h>

#define APE_SERVICES_OFFSET 0x00004000U
#define APE_SERVICES_REGION_SIZE 0x00001000U
#define APE_SERVICES_MAGIC 0x41504553U
#define APE_SERVICES_VERSION 1U

#define APE_SERVICES_FEATURE_TIME (1U << 0)
#define APE_SERVICES_FEATURE_ENTROPY (1U << 1)
#define APE_SERVICES_FEATURES (APE_SERVICES_FEATURE_TIME | \
			       APE_SERVICES_FEATURE_ENTROPY)

#define APE_SERVICES_ENTROPY_OFFSET 0x200U
#define APE_SERVICES_ENTROPY_SIZE 0x800U

/** @addtogroup shared_abi_services_contract
 * @{
 */

/**
 * @brief Host time snapshot and host-to-A9 entropy transport.
 *
 * Host and guest fields occupy separate cache lines. Time uses a sequence
 * counter: an odd value denotes an update in progress, while matching even
 * values before and after a read form a stable snapshot.
 */
struct ape_services_shared {
	__u32 magic;          /**< Must equal APE_SERVICES_MAGIC. */
	__u32 version;        /**< Must equal APE_SERVICES_VERSION. */
	__u32 header_size;    /**< Size of this header in bytes. */
	__u32 region_size;    /**< Total services-region size in bytes. */
	__u32 features;       /**< Negotiated APE_SERVICES_FEATURE_* bits. */
	__u32 generation;     /**< A9 lifetime selected by the host. */
	__u32 entropy_offset; /**< Entropy-ring byte offset from region base. */
	__u32 entropy_size;   /**< Entropy-ring capacity in bytes. */
	__u32 reserved_config[8]; /**< Must be zero; completes configuration line. */

	__u32 time_sequence; /**< Host seqlock: odd while updating, even when stable. */
	__u32 realtime_seconds_low; /**< Low 32 bits of Unix realtime seconds. */
	__u32 realtime_seconds_high; /**< High 32 bits of Unix realtime seconds. */
	__u32 realtime_nanoseconds; /**< Realtime fractional second, 0..999999999. */
	__u32 monotonic_seconds_low; /**< Low 32 bits of host monotonic seconds. */
	__u32 monotonic_seconds_high; /**< High 32 bits of host monotonic seconds. */
	__u32 monotonic_nanoseconds; /**< Monotonic fraction, 0..999999999. */
	__u32 reserved_time[9]; /**< Must be zero; isolates the host time writer. */

	__u32 entropy_producer; /**< Host-written monotonic byte position. */
	__u32 entropy_failures; /**< Host entropy-source failure count. */
	__u32 reserved_entropy_producer[14]; /**< Must be zero; host writer padding. */

	__u32 entropy_consumer; /**< A9-written monotonic byte position. */
	__u32 entropy_requests; /**< A9 demand publication counter. */
	__u32 reserved_entropy_consumer[14]; /**< Must be zero; A9 writer padding. */
};

/** @} */

#endif
