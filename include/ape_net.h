/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef _APE_NET_H
#define _APE_NET_H

#include <linux/types.h>

/* Fixed v1 arena in the low 16 MiB excluded from the A9 Linux allocator. */
#define APE_NET_OFFSET			0x00100000U
#define APE_NET_REGION_SIZE		0x00200000U
#define APE_NET_MAGIC			0x4150454eU /* "APEN" */
#define APE_NET_VERSION			1U

#define APE_NET_QUEUE_SIZE		256U
#define APE_NET_BUFFER_SIZE		2048U
#define APE_NET_MTU			1500U
#define APE_NET_MIN_FRAME_SIZE		14U
#define APE_NET_MAX_FRAME_SIZE		1518U

#define APE_NET_TX_DESC_OFFSET		0x00001000U
#define APE_NET_RX_DESC_OFFSET		0x00002000U
#define APE_NET_TX_BUFFER_OFFSET	0x00010000U
#define APE_NET_RX_BUFFER_OFFSET	0x00090000U

#define APE_NET_FEATURE_FIXED_SLOTS	(1U << 0)

#define APE_NET_STATUS_HOST_READY	(1U << 0)
#define APE_NET_STATUS_GUEST_READY	(1U << 1)
#define APE_NET_STATUS_LINK_UP		(1U << 2)
#define APE_NET_STATUS_FAILED		(1U << 31)

#define APE_NET_DESC_READY		(1U << 0)

/** @addtogroup shared_abi_ethernet_contract
 * @{
 */

/**
 * @brief One fixed-slot Ethernet descriptor.
 *
 * All fields are native little-endian. Each queue is single-producer,
 * single-consumer. A producer publishes slot contents before incrementing its
 * producer counter; a consumer releases the slot before incrementing its
 * consumer counter. The sequence is the 32-bit producer value that identifies
 * the slot contents within the current queue generation. Reset isolation
 * comes from reinitializing the queues and checking the generation.
 *
 * TX means A9-to-host and RX means host-to-A9, matching the guest net_device.
 */
struct ape_net_desc {
	__u32 length;   /**< Frame length from APE_NET_MIN_FRAME_SIZE through APE_NET_MAX_FRAME_SIZE. */
	__u32 flags;    /**< Descriptor state bits; APE_NET_DESC_READY publishes data. */
	__u32 sequence; /**< Absolute producer value associated with this slot. */
	__u32 reserved; /**< Must be zero. */
};

/** @brief Cache-line-isolated queue position and traffic counters. */
struct ape_net_index {
	__u32 value;        /**< Monotonic queue position owned by this endpoint. */
	__u32 packets;      /**< Frames published or valid slots released. */
	__u32 bytes;        /**< Bytes published or released in valid slots. */
	__u32 errors;       /**< Rejected slots or local delivery errors. */
	__u32 reserved[12]; /**< Must be zero; pads the writer domain to 64 bytes. */
};

/** @brief Cache-line-isolated host or guest network status word. */
struct ape_net_status {
	__u32 value;        /**< APE_NET_STATUS_* bits published by this endpoint. */
	__u32 reserved[15]; /**< Must be zero; pads the writer domain to 64 bytes. */
};

/**
 * @brief Versioned layout and independently owned indices for both queues.
 *
 * TX is A9-to-host and RX is host-to-A9. Each producer publishes slot data
 * before its index; each consumer releases a slot before its index.
 */
struct ape_net_shared {
	/* Immutable configuration, except generation during host reset. */
	__u32 magic;            /**< Must equal APE_NET_MAGIC. */
	__u32 version;          /**< Must equal APE_NET_VERSION. */
	__u32 header_size;      /**< Size of this header in bytes. */
	__u32 region_size;      /**< Total mapped network-region size in bytes. */
	__u32 features;         /**< Negotiated APE_NET_FEATURE_* bits. */
	__u32 generation;       /**< A9 lifetime selected by the host. */
	__u32 mtu;              /**< Guest netdev MTU in bytes. */
	__u32 queue_size;       /**< Descriptor and fixed-slot count per direction. */
	__u32 buffer_size;      /**< Bytes reserved for each fixed frame slot. */
	__u32 tx_desc_offset;   /**< A9-to-host descriptor offset from region base. */
	__u32 tx_buffer_offset; /**< A9-to-host slot-data offset from region base. */
	__u32 rx_desc_offset;   /**< Host-to-A9 descriptor offset from region base. */
	__u32 rx_buffer_offset; /**< Host-to-A9 slot-data offset from region base. */
	__u32 mac_lo;           /**< MAC bytes 0 through 3, byte 0 least significant. */
	__u32 mac_hi;           /**< MAC bytes 4 and 5; upper 16 bits must be zero. */
	__u32 reserved_config;  /**< Must be zero. */

	struct ape_net_status host_status;  /**< Host-written link status. */
	struct ape_net_status guest_status; /**< A9-written link status. */

	/* Each independently written counter occupies its own cache line. */
	struct ape_net_index tx_producer; /**< A9-written transmit publication. */
	struct ape_net_index tx_consumer; /**< Host-written transmit release. */
	struct ape_net_index rx_producer; /**< Host-written receive publication. */
	struct ape_net_index rx_consumer; /**< A9-written receive release. */
};

/** @} */

#endif /* _APE_NET_H */
