/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_DEVICE_H
#define APE_DEVICE_H

#include <stdbool.h>
#include <stdint.h>

struct ape_device;
struct ape_linux_event;
struct ape_linux_info;

/** @ingroup ape_service_functions
 * Cumulative operations observed through one exclusive device open. */
struct ape_device_activity {
	/** Successful reset releases requested through this object. */
	uint64_t boots;
	/** Reset assertions requested through this object. */
	uint64_t resets;
	/** Host-to-A9 doorbells requested by the service. */
	uint64_t doorbell_requests;
	/** Requests merged into a retained mask because the mailbox was busy. */
	uint64_t doorbell_coalesced;
	/** Retry-safe KMD event snapshots consumed by the service. */
	uint64_t event_snapshots;
	/** Event snapshots containing an A9 mailbox notification. */
	uint64_t mailbox_events;
};

/**
 * @ingroup ape_service_functions
 *
 * Open the exclusive APE control device and create an ownership object.
 *
 * @return A new device object, or NULL with errno set on failure.
 */
struct ape_device *ape_device_open(void);
/**
 * @ingroup ape_service_functions
 *
 * Read the APE KMD's advertised ABI and current hardware state.
 *
 * @param device Open exclusive device object.
 * @param info Destination initialized and filled by the GET_INFO ioctl.
 * @return 0 on success, or -1 with errno set on failure.
 */
int ape_device_get_info(struct ape_device *device,
			struct ape_linux_info *info);
/**
 * @ingroup ape_service_functions
 *
 * Allocate and map one fixed-IOVA A9 RAM window.
 *
 * The device must be open, idle, and have no existing allocation. On success
 * the returned ownership object retains both the allocation and its DMA-buf
 * mapping until ape_device_close(). The A9 remains in reset throughout.
 *
 * @param device Exclusive APE device ownership object.
 * @param size Requested byte size, subject to the KMD allocation policy.
 * @return 0 on success, or -1 with errno set. After a mapping error, a
 * failed rollback retains allocation ownership for ape_device_close().
 */
int ape_device_allocate(struct ape_device *device, uint64_t size);
/**
 * @ingroup ape_service_functions
 *
 * Register a private nonblocking eventfd for selected APE KMD events.
 *
 * @param device Open device without an existing event registration.
 * @param events Bitmask of APE_LINUX_EVENT_* notifications to accept.
 * @return 0 on success, or -1 with errno set; failure closes any eventfd
 * created by this call.
 */
int ape_device_enable_events(struct ape_device *device, uint32_t events);
/**
 * @ingroup ape_service_functions
 *
 * Release A9 reset at a validated entry point.
 *
 * All images and shared channels must be fully published before this call.
 * The KMD revalidates the entry IOVA and timer-rate contract before allowing
 * the A9 to execute. An ioctl failure makes reset confirmation uncertain.
 * Confirm reset with ape_device_stop() before attempting another boot.
 *
 * @param device Device with a live allocation and no running A9.
 * @param entry_iova A9-visible reset entry inside the live allocation.
 * @param timer_rate_hz Timer rate encoded into the selected guest DT.
 * @return 0 on success, or -1 with errno set.
 */
int ape_device_boot(struct ape_device *device, uint64_t entry_iova,
		    uint64_t timer_rate_hz);
/**
 * @ingroup ape_service_functions
 *
 * Assert A9 reset while retaining the allocation and host mappings.
 *
 * Calling this for a device already confirmed in reset is idempotent.
 * A failed BOOT or STOP requires a successful STOP before reset is confirmed.
 *
 * @param device Open device object.
 * @return 0 when stopped, or -1 with errno set on failure.
 */
int ape_device_stop(struct ape_device *device);
/**
 * @ingroup ape_service_functions
 *
 * Notify the A9 after callers have published shared-memory state.
 *
 * Callers must complete release publication before invoking this function.
 * Busy-mailbox requests are merged into a retained channel mask. The owner
 * must call ape_device_flush_kicks() until delivery, even without new events.
 * These operations are serialized by the single session thread. Successful
 * stop discards pending hints before the next guest generation.
 *
 * @param device Device whose A9 is running.
 * @param events Valid host-to-A9 mailbox event bits.
 * @return 0 when delivered or queued for retry, or -1 with errno on error.
 */
int ape_device_kick(struct ape_device *device, uint32_t events);
/**
 * @ingroup ape_service_functions
 *
 * Attempt one nonblocking delivery of retained host-to-guest channel bits.
 *
 * @param device Exclusive device object owned by the session thread.
 * @return 0 when no hints remain, 1 when the mailbox is still busy, or -1
 * with errno on another error. Pending bits are cleared only on successful
 * delivery or stop. A busy result requires another attempt without relying
 * on a guest-to-host notification.
 */
int ape_device_flush_kicks(struct ape_device *device);
/**
 * @ingroup ape_service_functions
 *
 * Consume the current retry-safe KMD event snapshot without blocking.
 *
 * The private eventfd is drained first and GET_EVENT then copies the pending
 * bitmask. Event bits are wakeup hints; callers must rescan shared state.
 *
 * @param device Device with event delivery enabled.
 * @param event Receives the current event snapshot.
 * @return 0 on success, including an empty snapshot, or -1 on error.
 */
int ape_device_take_event(struct ape_device *device,
			  struct ape_linux_event *event);
/* Inspect committed early failure records in the current prepared mapping. */
bool ape_device_monitor_failed(const struct ape_device *device);

/**
 * @ingroup ape_service_functions
 *
 * Wait for a compatible console READY publication in the prepared mapping.
 * Rescan periodically and on eventfd wakeups. A monitor failure hint or
 * committed early diagnostic failure takes precedence over console readiness.
 * Only inspect diagnostic records that fit in the allocation.
 *
 * @param device Device with event delivery enabled.
 * @param timeout_ms Positive total wait in milliseconds.
 * @return 0 on readiness, or -1 with errno set, including EPROTO for a
 * monitor failure and ETIMEDOUT if readiness was not observed in time.
 */
int ape_device_wait_monitor(struct ape_device *device, int timeout_ms);
/**
 * @ingroup ape_service_functions
 *
 * Drain stale eventfd wakeups before starting a new A9 generation.
 *
 * This clears only the eventfd counter; callers separately rescan or consume
 * authoritative KMD and shared-memory state.
 *
 * @param device Device with event delivery enabled.
 * @return 0 when drained, or -1 with errno set on failure.
 */
int ape_device_drain_events(struct ape_device *device);

/**
 * Return the userspace mapping of the live A9 allocation.
 *
 * @param device Device ownership object, which may be NULL.
 * @return Mapping base, or MAP_FAILED when unavailable.
 */
void *ape_device_mapping(const struct ape_device *device);
/**
 * Return the allocated A9 memory size.
 *
 * @param device Device ownership object, which may be NULL.
 * @return Allocation size in bytes, or zero when unavailable.
 */
uint64_t ape_device_size(const struct ape_device *device);
/**
 * Return the A9-visible base address of the allocation.
 *
 * @param device Device ownership object, which may be NULL.
 * @return Allocation IOVA, or zero when unavailable.
 */
uint64_t ape_device_iova(const struct ape_device *device);
/**
 * Return the eventfd used by the session poll loop.
 *
 * @param device Device ownership object, which may be NULL.
 * @return Nonnegative eventfd, or -1 when event delivery is unavailable.
 */
int ape_device_event_fd(const struct ape_device *device);
/**
 * Test whether this object has successfully released A9 reset.
 *
 * @param device Device ownership object, which may be NULL.
 * @return true when the A9 is recorded as running.
 */
bool ape_device_running(const struct ape_device *device);
/* A failed STOP or BOOT does not establish reset. */
bool ape_device_reset_confirmed(const struct ape_device *device);

/**
 * @ingroup ape_service_functions
 *
 * Return cumulative activity counters for this exclusive open session.
 *
 * @param device Device object, or NULL for an all-zero snapshot.
 * @param activity Destination snapshot; a NULL destination is ignored.
 */
void ape_device_get_activity(const struct ape_device *device,
			     struct ape_device_activity *activity);

/**
 * @ingroup ape_service_functions
 *
 * Perform best-effort ordered teardown and destroy the device object.
 *
 * Teardown stops the A9 before removing events, mappings, DMA-buf ownership,
 * the KMD allocation, and the control fd. The object is consumed even if a
 * cleanup operation fails. Passing NULL is a successful no-op.
 *
 * @param device Device object to consume, or NULL.
 * @return 0 when every step succeeded, or -1 with errno set to the first
 * cleanup failure.
 */
int ape_device_close(struct ape_device *device);

#endif /* APE_DEVICE_H */
