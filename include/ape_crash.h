/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_CRASH_H
#define APE_CRASH_H

#include <linux/types.h>

#define APE_CRASH_OFFSET 0x00005000U
#define APE_CRASH_REGION_SIZE 0x00009000U
#define APE_CRASH_MAGIC 0x41504352U
#define APE_CRASH_VERSION 1U

#define APE_CRASH_FEATURE_KMSG (1U << 0)
#define APE_CRASH_FEATURE_REGISTERS (1U << 1)
#define APE_CRASH_FEATURES (APE_CRASH_FEATURE_KMSG | \
			    APE_CRASH_FEATURE_REGISTERS)

#define APE_CRASH_DESCRIPTION_OFFSET 0x100U
#define APE_CRASH_DESCRIPTION_SIZE 0x100U
#define APE_CRASH_LOG_OFFSET 0x200U
#define APE_CRASH_LOG_SIZE (APE_CRASH_REGION_SIZE - APE_CRASH_LOG_OFFSET)

/** @addtogroup shared_abi_crash_contract
 * @{
 */

/** @brief Linux crash classification published to the host. */
enum ape_crash_type {
	APE_CRASH_TYPE_NONE = 0,  /**< No crash record is published. */
	APE_CRASH_TYPE_OOPS = 1,  /**< Recoverable kernel oops. */
	APE_CRASH_TYPE_PANIC = 2, /**< Terminal kernel panic. */
};

/** @} */

#define APE_CRASH_FLAG_REGISTERS_VALID (1U << 0)
#define APE_CRASH_FLAG_LOG_VALID (1U << 1)
#define APE_CRASH_FLAG_LOG_TRUNCATED (1U << 2)
#define APE_CRASH_FLAG_DESCRIPTION_VALID (1U << 3)
#define APE_CRASH_FLAG_REGISTERS_FROM_OOPS (1U << 4)

/** @addtogroup shared_abi_crash_contract
 * @{
 */

/**
 * @brief Stable Linux oops or panic snapshot visible to the APE Service.
 *
 * The host owns the first cache line and initializes it before each boot.
 * Linux owns the remaining fields and publishes an even sequence last.
 * registers[] follows the ARM pt_regs order: r0-r15, CPSR, original r0.
 */
struct ape_crash_shared {
	__u32 magic;       /**< Must equal APE_CRASH_MAGIC. */
	__u32 version;     /**< Must equal APE_CRASH_VERSION. */
	__u32 header_size; /**< Size of this header in bytes. */
	__u32 region_size; /**< Total crash-region size in bytes. */
	__u32 features;    /**< Negotiated APE_CRASH_FEATURE_* bits. */
	__u32 generation;  /**< A9 lifetime selected by the host. */
	__u32 description_offset; /**< Description byte offset from region base. */
	__u32 description_size; /**< Description buffer capacity in bytes. */
	__u32 log_offset;  /**< Printk-tail byte offset from region base. */
	__u32 log_size;    /**< Printk-tail buffer capacity in bytes. */
	__u32 reserved_config[6]; /**< Must be zero; completes host-owned line. */

	__u32 sequence; /**< Linux seqlock: odd while updating, even when stable. */
	__u32 type;     /**< One enum ape_crash_type value. */
	__u32 flags;    /**< APE_CRASH_FLAG_* validity and provenance bits. */
	__u32 cpu;      /**< Logical A9 CPU number that published the record. */
	__u32 pid;      /**< Linux task ID active at publication. */
	__u32 reason;   /**< Numeric enum kmsg_dump_reason value. */
	__u32 log_length; /**< Valid printk-tail bytes at log_offset. */
	__u32 description_length; /**< Valid description bytes, excluding NUL. */
	__u32 uptime_seconds_low; /**< Low 32 bits of guest uptime seconds. */
	__u32 uptime_seconds_high; /**< High 32 bits of guest uptime seconds. */
	__u32 comm[4];  /**< Current task name as 16 packed bytes. */
	__u32 reserved_guest[2]; /**< Must be zero; completes metadata line. */

	__u32 registers[18]; /**< ARM r0-r15, CPSR, and original r0. */
	__u32 die_error; /**< ARM die-notifier error code when registers are valid. */
	__u32 trap;      /**< ARM trap number when registers are valid. */
	__u32 signal;    /**< Linux signal number associated with the oops. */
	__u32 reserved_registers[11]; /**< Must be zero; reserved register metadata. */
};

/** @} */

#endif
