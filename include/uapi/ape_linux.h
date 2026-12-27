/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef _UAPI_APE_LINUX_H
#define _UAPI_APE_LINUX_H

#include <linux/ioctl.h>
#include <linux/types.h>

#define APE_LINUX_ABI_VERSION 9U
#define APE_LINUX_A9_TIMER_DIVIDER 2U

/** @addtogroup shared_abi_host_control_contract
 * @{
 */

/** @brief APE KMD lifecycle states returned by ape_linux_info::state. */
enum ape_linux_state {
	APE_LINUX_STATE_OFF = 0, /**< Driver is not bound to usable hardware. */
	APE_LINUX_STATE_RESET = 1, /**< A9 is reset with no live allocation. */
	APE_LINUX_STATE_RAM_ALLOCATED = 2, /**< A9 RAM exists while reset is held. */
	APE_LINUX_STATE_IMAGE_READY = 3, /**< Reserved boot-transition state. */
	APE_LINUX_STATE_RUNNING = 4, /**< Reset is released and A9 may access RAM. */
	APE_LINUX_STATE_RAM_ALLOCATING = 5, /**< Allocation is in progress. */
};

/** @brief Capability bits returned by ape_linux_info::features. */
enum ape_linux_feature {
	APE_LINUX_FEATURE_REG_READ = 1U << 0, /**< Allowlisted register reads. */
	APE_LINUX_FEATURE_RAM_DMABUF = 1U << 1, /**< DMA-buf RAM export. */
	APE_LINUX_FEATURE_BOOT = 1U << 2, /**< Validated reset release. */
	APE_LINUX_FEATURE_EVENTFD = 1U << 3, /**< eventfd notification. */
	APE_LINUX_FEATURE_CONSOLE = 1U << 4, /**< Shared console region. */
	APE_LINUX_FEATURE_VECTOR_TABLE = 1U << 5, /**< EVP vector synthesis. */
	APE_LINUX_FEATURE_NET_DOORBELL = 1U << 6, /**< Network event bits. */
	APE_LINUX_FEATURE_CLOCK_INFO = 1U << 7, /**< Effective clock reporting. */
	APE_LINUX_FEATURE_CLOCK_CONFIG = 1U << 8, /**< Module clock policy. */
	APE_LINUX_FEATURE_CONTROL_DOORBELL = 1U << 9, /**< Lifecycle events. */
	APE_LINUX_FEATURE_SERVICES_DOORBELL = 1U << 10, /**< Service events. */
	APE_LINUX_FEATURE_CRASH_REPORTING = 1U << 11, /**< Crash events. */
};

/** @brief Indices into ape_linux_info::clock_rate_hz. */
enum ape_linux_clock {
	APE_LINUX_CLOCK_APE = 0, /**< APE fabric clock. */
	APE_LINUX_CLOCK_ADSP, /**< Clock-provider `adsp` parent clock. */
	APE_LINUX_CLOCK_ADSP_CPU_ABUS, /**< A9 CPU/bus clock. */
	APE_LINUX_CLOCK_ADSP_NEON, /**< A9 NEON clock. */
	APE_LINUX_CLOCK_APB2APE, /**< Host APB-to-APE interface clock. */
	APE_LINUX_CLOCK_COUNT, /**< Number of reported clocks; not a clock ID. */
};

/** @brief Coalescible events exposed through poll, eventfd, and GET_EVENT. */
enum ape_linux_event_type {
	APE_LINUX_EVENT_MAILBOX_RX = 1U << 0, /**< Any A9 mailbox reception. */
	APE_LINUX_EVENT_CONSOLE_RX = 1U << 1, /**< A9 console output available. */
	APE_LINUX_EVENT_MONITOR_READY = 1U << 2, /**< Boot monitor is ready. */
	APE_LINUX_EVENT_MONITOR_CRASH = 1U << 3, /**< Monitor exception record. */
	APE_LINUX_EVENT_LINUX_BOOT = 1U << 4, /**< Monitor entered Linux. */
	APE_LINUX_EVENT_CONSOLE_TX_SPACE = 1U << 5, /**< A9 released input space. */
	APE_LINUX_EVENT_NET_TX = 1U << 6, /**< A9 Ethernet frames available. */
	APE_LINUX_EVENT_NET_RX_SPACE = 1U << 7, /**< A9 released receive slots. */
	APE_LINUX_EVENT_NET_STATE = 1U << 8, /**< A9 network state changed. */
	APE_LINUX_EVENT_CONTROL = 1U << 9, /**< Lifecycle state changed. */
	APE_LINUX_EVENT_SERVICES = 1U << 10, /**< Service state changed. */
	APE_LINUX_EVENT_CRASH = 1U << 11, /**< Linux crash record changed. */
};

/** @} */

#define APE_LINUX_EVENT_ALL (APE_LINUX_EVENT_MAILBOX_RX | \
			     APE_LINUX_EVENT_CONSOLE_RX | \
			     APE_LINUX_EVENT_MONITOR_READY | \
			     APE_LINUX_EVENT_MONITOR_CRASH | \
			     APE_LINUX_EVENT_LINUX_BOOT | \
			     APE_LINUX_EVENT_CONSOLE_TX_SPACE | \
			     APE_LINUX_EVENT_NET_TX | \
			     APE_LINUX_EVENT_NET_RX_SPACE | \
			     APE_LINUX_EVENT_NET_STATE | \
			     APE_LINUX_EVENT_CONTROL | \
			     APE_LINUX_EVENT_SERVICES | \
			     APE_LINUX_EVENT_CRASH)

/* Mailbox payload bits; bit 31 is the hardware valid tag. */
#define APE_LINUX_MBOX_VALID (1U << 31)
#define APE_LINUX_MBOX_CONSOLE_RX (1U << 0)
#define APE_LINUX_MBOX_MONITOR_READY (1U << 1)
#define APE_LINUX_MBOX_MONITOR_CRASH (1U << 2)
#define APE_LINUX_MBOX_LINUX_BOOT (1U << 3)
#define APE_LINUX_MBOX_CONSOLE_TX_SPACE (1U << 4)
#define APE_LINUX_MBOX_NET_TX (1U << 5)
#define APE_LINUX_MBOX_NET_RX_SPACE (1U << 6)
#define APE_LINUX_MBOX_NET_STATE (1U << 7)
#define APE_LINUX_MBOX_CONTROL (1U << 8)
#define APE_LINUX_MBOX_SERVICES (1U << 9)
#define APE_LINUX_MBOX_CRASH (1U << 10)
/* The same bits describe the opposite queue direction when host-to-A9. */
#define APE_LINUX_MBOX_NET_RX APE_LINUX_MBOX_NET_TX
#define APE_LINUX_MBOX_NET_TX_SPACE APE_LINUX_MBOX_NET_RX_SPACE
#define APE_LINUX_MBOX_CONSOLE_TX (APE_LINUX_MBOX_VALID | 1U)

/**
 * @ingroup shared_abi_host_control_contract
 * @brief Host-to-guest mailbox channel hints, excluding the hardware valid tag.
 *
 * These bits request a rescan of the corresponding shared endpoints; they
 * carry no endpoint payload and may be coalesced. They are mailbox protocol
 * bits, not the APE_LINUX_EVENT_* flags returned by the host GET_EVENT ioctl.
 */
#define APE_LINUX_MBOX_HOST_EVENTS (APE_LINUX_MBOX_CONSOLE_RX | \
				    APE_LINUX_MBOX_NET_TX | \
				    APE_LINUX_MBOX_NET_RX_SPACE | \
				    APE_LINUX_MBOX_NET_STATE | \
				    APE_LINUX_MBOX_CONTROL | \
				    APE_LINUX_MBOX_SERVICES)
/* Fixed initial location and layout of the shared virtual-UART rings. */
#define APE_LINUX_CONSOLE_OFFSET 0x1000U
#define APE_LINUX_CONSOLE_MAGIC 0x41504543U
#define APE_LINUX_CONSOLE_VERSION 1U
#define APE_LINUX_CONSOLE_HEADER_SIZE 320U
#define APE_LINUX_CONSOLE_TX_OFFSET 0x200U
#define APE_LINUX_CONSOLE_RX_OFFSET 0x600U
#define APE_LINUX_CONSOLE_RING_SIZE 0x400U
#define APE_LINUX_CONSOLE_FLAG_READY (1U << 0)
#define APE_LINUX_CONSOLE_FLAG_IRQ_READY (1U << 1)

/** @addtogroup shared_abi_console_contract
 * @{
 */

/**
 * @brief Shared configuration and ring indices for the monitor/Linux console.
 *
 * Single-producer/single-consumer indices are monotonically increasing.
 * A ring is empty when producer == consumer and full when their unsigned
 * difference equals the ring size. Each ownership domain occupies a
 * separate 64-byte cache line.
 */
struct ape_linux_console_shared {
	__u32 magic;       /**< Must equal APE_LINUX_CONSOLE_MAGIC. */
	__u32 version;     /**< Must equal APE_LINUX_CONSOLE_VERSION. */
	__u32 header_size; /**< Size of this header in bytes. */
	__u32 flags;       /**< APE_LINUX_CONSOLE_FLAG_* readiness bits. */
	__u32 tx_offset;   /**< Host-to-A9 byte-ring offset from console base. */
	__u32 tx_size;     /**< Host-to-A9 byte-ring capacity. */
	__u32 rx_offset;   /**< A9-to-host byte-ring offset from console base. */
	__u32 rx_size;     /**< A9-to-host byte-ring capacity. */
	__u32 reserved_config[8]; /**< Must be zero; completes config cache line. */

	__u32 tx_producer; /**< Host-written monotonic input position. */
	__u32 tx_dropped;  /**< Host input bytes deliberately discarded. */
	__u32 reserved_tx_producer[14]; /**< Must be zero; host-writer padding. */

	__u32 tx_consumer; /**< A9-written monotonic input-consumption position. */
	__u32 reserved_tx_consumer[15]; /**< Must be zero; A9-writer padding. */

	__u32 rx_producer; /**< A9-written monotonic output position. */
	__u32 rx_dropped;  /**< A9 output bytes discarded because the ring was full. */
	__u32 reserved_rx_producer[14]; /**< Must be zero; A9-writer padding. */

	__u32 rx_consumer; /**< Host-written monotonic output-consumption position. */
	__u32 reserved_rx_consumer[15]; /**< Must be zero; host-writer padding. */
};

/** @} */

/* Fixed stage-0 control area and recommended ARM zImage placement. */
#define APE_LINUX_CONTROL_SIZE 0x10000U
#define APE_LINUX_GUEST_RAM_OFFSET 0x01000000U
#define APE_LINUX_LOW_RESERVED_SIZE APE_LINUX_GUEST_RAM_OFFSET
#define APE_LINUX_BOOT_DESC_OFFSET 0x2000U
#define APE_LINUX_CRASH_OFFSET 0x2080U
#define APE_LINUX_KERNEL_OFFSET 0x02000000U
#define APE_LINUX_DTB_OFFSET 0x08000000U
#define APE_LINUX_INITRD_ALIGN 0x00200000U
#define APE_LINUX_MIN_BOOT_RAM 0x0a000000U

#define APE_LINUX_BOOT_MAGIC 0x41504542U
#define APE_LINUX_BOOT_VERSION 1U
#define APE_LINUX_BOOT_FLAG_LINUX (1U << 0)

/** @addtogroup shared_abi_host_control_contract
 * @{
 */

/** @brief Boot-descriptor publication states. */
enum ape_linux_boot_state {
	APE_LINUX_BOOT_EMPTY = 0, /**< No handoff request is published. */
	APE_LINUX_BOOT_READY = 1, /**< Host has published a complete descriptor. */
	APE_LINUX_BOOT_ENTERED = 2, /**< Monitor accepted the descriptor. */
	APE_LINUX_BOOT_ERROR = 3, /**< Monitor rejected the descriptor. */
};

/** @brief Monitor validation result when the boot state is ERROR. */
enum ape_linux_boot_error {
	APE_LINUX_BOOT_ERROR_NONE = 0, /**< No validation error. */
	APE_LINUX_BOOT_ERROR_HEADER = 1, /**< Bad version, size, flags, or state. */
	APE_LINUX_BOOT_ERROR_RANGE = 2, /**< Image lies outside A9-visible RAM. */
	APE_LINUX_BOOT_ERROR_DTB = 3, /**< DTB address or size is invalid. */
};

/**
 * @brief Host-published Linux image descriptor consumed by the boot monitor.
 *
 * All image addresses are A9 IOVAs within the live allocation. The host
 * publishes a fully initialized descriptor before setting state to
 * APE_LINUX_BOOT_READY; the monitor validates it before entering the zImage.
 */
struct ape_linux_boot_desc {
	__u32 magic;       /**< Must equal APE_LINUX_BOOT_MAGIC. */
	__u32 version;     /**< Must equal APE_LINUX_BOOT_VERSION. */
	__u32 header_size; /**< Size of this descriptor in bytes. */
	__u32 flags;       /**< APE_LINUX_BOOT_FLAG_* image-format bits. */
	__u32 state;       /**< One enum ape_linux_boot_state value. */
	__u32 error;       /**< One enum ape_linux_boot_error value. */
	__u32 ram_base;    /**< Base A9 IOVA of the live allocation. */
	__u32 ram_size;    /**< Allocation size in bytes. */
	__u32 kernel_iova; /**< A9 IOVA of the ARM zImage. */
	__u32 kernel_size; /**< zImage extent in bytes. */
	__u32 dtb_iova;    /**< A9 IOVA of the flattened device tree. */
	__u32 dtb_size;    /**< Flattened device-tree extent in bytes. */
	__u32 initrd_iova; /**< A9 IOVA of initramfs, or zero when absent. */
	__u32 initrd_size; /**< Initramfs extent in bytes, or zero when absent. */
	__u32 machine_type; /**< ARM machine ID placed in r1 at zImage entry. */
	__u32 reserved0;   /**< Must be zero. */
	__u32 reserved[16]; /**< Must be zero. */
};

/** @} */

#define APE_LINUX_CRASH_MAGIC 0x41504558U
#define APE_LINUX_CRASH_VERSION 1U

/** @addtogroup shared_abi_host_control_contract
 * @{
 */

/** @brief ARM exception classes captured by the boot monitor. */
enum ape_linux_exception {
	APE_LINUX_EXCEPTION_UNDEFINED = 1, /**< Undefined instruction. */
	APE_LINUX_EXCEPTION_SVC = 2, /**< Supervisor call. */
	APE_LINUX_EXCEPTION_PREFETCH_ABORT = 3, /**< Instruction fetch abort. */
	APE_LINUX_EXCEPTION_DATA_ABORT = 4, /**< Data access abort. */
	APE_LINUX_EXCEPTION_RESERVED = 5, /**< Reserved vector. */
	APE_LINUX_EXCEPTION_IRQ = 6, /**< Normal interrupt. */
	APE_LINUX_EXCEPTION_FIQ = 7, /**< Fast interrupt. */
};

/**
 * @brief Reset-stage exception record published by the A9 Boot Monitor.
 *
 * This compact record is separate from ape_crash_shared because it must work
 * before Linux and its crash-reporting driver are running. It captures the
 * exception handler's entry state. The saved address is the exception-mode
 * LR minus 4 for undefined instruction, prefetch abort, IRQ and FIQ, minus
 * 8 for data abort, and unchanged for SVC and the reserved vector.
 * DFSR, IFSR, DFAR and IFAR are captured as raw architectural values.
 * Interpret them for the current exception only where the ARM architecture
 * defines them as valid for that exception class and fault status.
 */
struct ape_linux_crash_record {
	__u32 magic;     /**< Must equal APE_LINUX_CRASH_MAGIC when valid. */
	__u32 version;   /**< Must equal APE_LINUX_CRASH_VERSION. */
	__u32 exception; /**< One enum ape_linux_exception value. */
	__u32 cpsr;      /**< Interrupted CPSR saved in the exception-mode SPSR. */
	__u32 registers[13]; /**< Entry r0–r12, including the FIQ bank of r8–r12 on FIQ. */
	__u32 sp;        /**< Exception-mode SP before saving the entry frame. */
	__u32 lr;        /**< Adjusted exception-mode LR saved by the entry stub. */
	__u32 pc;        /**< Same adjusted address as lr; a resume address for IRQ/FIQ. */
	__u32 dfsr;      /**< ARM data-fault status register. */
	__u32 ifsr;      /**< ARM instruction-fault status register. */
	__u32 dfar;      /**< ARM data-fault address register. */
	__u32 ifar;      /**< ARM instruction-fault address register. */
	__u32 reserved[8]; /**< Must be zero. */
};

/** @} */

/** @addtogroup shared_abi_host_control_contract
 * @{
 */

/** @brief Register windows accepted by the diagnostic read ioctl. */
enum ape_linux_reg_block {
	APE_LINUX_REG_AMC = 0, /**< APE memory-controller registers. */
	APE_LINUX_REG_AMISC = 1, /**< APE miscellaneous and mailbox registers. */
	APE_LINUX_REG_ABRIDGE = 2, /**< APE bridge registers. */
};

/** @brief APE KMD capabilities, resources, state, and effective clock rates. */
struct ape_linux_info {
	__u32 abi_version; /**< APE_LINUX_ABI_VERSION implemented by the KMD. */
	__u32 state;       /**< Current enum ape_linux_state value. */
	__u32 features;    /**< Supported enum ape_linux_feature bit mask. */
	__u32 reserved0;   /**< Zero. */
	__u64 dma_mask;    /**< DMA address mask usable for A9-visible RAM. */
	__u64 evp_base;    /**< Physical base of the exception-vector region. */
	__u32 evp_size;    /**< Exception-vector region size in bytes. */
	__u32 reserved1;   /**< Zero. */
	__u64 register_base[3]; /**< Physical base by enum ape_linux_reg_block. */
	__u32 register_size[3]; /**< Window size by enum ape_linux_reg_block. */
	__u32 reserved2;   /**< Zero. */
	__u64 clock_rate_hz[APE_LINUX_CLOCK_COUNT]; /**< Effective rates in Hz. */
	__u64 timer_rate_hz; /**< Divided A9 timer input rate in Hz. */
	__u64 emc_rate_hz; /**< Observed external-memory-controller rate in Hz. */
	__u64 emc_floor_hz; /**< Floor requested by the KMD in Hz, or zero. */
};

/** @brief Allowlisted diagnostic read from one APE register block. */
struct ape_linux_reg_read {
	__u32 block;    /**< Input enum ape_linux_reg_block value. */
	__u32 offset;   /**< Input byte offset, 32-bit aligned and allowlisted. */
	__u32 value;    /**< Output 32-bit register value. */
	__u32 reserved; /**< Must be zero. */
};

/** @brief A9 RAM allocation request and returned IOVA/DMA-buf handle. */
struct ape_linux_alloc_ram {
	__u64 size;       /**< In/out requested and page-aligned allocated bytes. */
	__u64 iova_base;  /**< Output base A9 IOVA; must be zero on input. */
	__s32 dmabuf_fd;  /**< Output close-on-exec DMA-buf fd; zero on input. */
	__u32 flags;      /**< Must be zero for this ABI version. */
	__u64 reserved[4]; /**< Must be zero. */
};

/** @brief Reset-release request for an image in the caller's live allocation. */
struct ape_linux_boot {
	__u64 entry_iova; /**< A9 entry IOVA inside the caller's live allocation. */
	__u32 flags;      /**< APE_LINUX_BOOT_* options. */
	__u32 timer_rate_hz; /**< Expected divided timer Hz, or zero to skip check. */
	__u64 reserved[4]; /**< Must be zero. */
};

/** @} */

#define APE_LINUX_BOOT_USE_VECTOR_TABLE (1U << 0)

/** @addtogroup shared_abi_host_control_contract
 * @{
 */

/** @brief Eventfd registration and selected APE event mask. */
struct ape_linux_eventfd {
	__s32 eventfd; /**< Eventfd fd to register, or -1 to unregister. */
	__u32 events;  /**< APE_LINUX_EVENT_* mask signaled through this eventfd. */
};

/** @brief Retry-safe snapshot of pending APE KMD and mailbox events. */
struct ape_linux_event {
	__u32 events; /**< Consumed snapshot of pending APE_LINUX_EVENT_* bits. */
	__u32 mailbox_data; /**< Most recently observed raw A9 mailbox value. */
	__u64 reserved[4]; /**< Zero. */
};

/** @brief Validated event mask for one coalesced host-to-A9 doorbell. */
struct ape_linux_kick {
	__u32 events;   /**< Nonzero subset of APE_LINUX_MBOX_HOST_EVENTS. */
	__u32 reserved; /**< Must be zero. */
};

/** @} */

#define APE_LINUX_IOC_MAGIC 'A'
#define APE_LINUX_IOC_GET_INFO \
	_IOR(APE_LINUX_IOC_MAGIC, 0x00, struct ape_linux_info)
#define APE_LINUX_IOC_READ_REG \
	_IOWR(APE_LINUX_IOC_MAGIC, 0x01, struct ape_linux_reg_read)
#define APE_LINUX_IOC_ALLOC_RAM \
	_IOWR(APE_LINUX_IOC_MAGIC, 0x02, struct ape_linux_alloc_ram)
#define APE_LINUX_IOC_FREE_RAM \
	_IO(APE_LINUX_IOC_MAGIC, 0x03)
#define APE_LINUX_IOC_BOOT \
	_IOW(APE_LINUX_IOC_MAGIC, 0x04, struct ape_linux_boot)
#define APE_LINUX_IOC_STOP \
	_IO(APE_LINUX_IOC_MAGIC, 0x05)
#define APE_LINUX_IOC_SET_EVENTFD \
	_IOW(APE_LINUX_IOC_MAGIC, 0x06, struct ape_linux_eventfd)
#define APE_LINUX_IOC_GET_EVENT \
	_IOR(APE_LINUX_IOC_MAGIC, 0x07, struct ape_linux_event)
#define APE_LINUX_IOC_KICK_TX \
	_IO(APE_LINUX_IOC_MAGIC, 0x08)
#define APE_LINUX_IOC_KICK \
	_IOW(APE_LINUX_IOC_MAGIC, 0x09, struct ape_linux_kick)

#endif /* _UAPI_APE_LINUX_H */
