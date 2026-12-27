/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_CONSOLE_HOST_H
#define APE_CONSOLE_HOST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <sys/types.h>

struct ape_linux_console_shared;
struct ape_linux_boot_desc;
struct ape_linux_crash_record;

/* Invalidate early publications in mapped RAM while the producer is reset. */
void ape_monitor_invalidate(void *mapping, uint64_t size);
bool ape_monitor_exception_valid(const volatile struct ape_linux_crash_record *record);
bool ape_monitor_boot_rejected(const volatile struct ape_linux_boot_desc *descriptor);


/** Host view of one validated shared console channel. */
struct ape_console_host {
	/** Shared header inside the caller-owned A9 allocation mapping. */
	volatile struct ape_linux_console_shared *shared;
};

/**
 * @ingroup ape_service_functions
 *
 * Validate and attach a host view to the console region.
 *
 * @param console Unattached host view to initialize.
 * @param allocation Base of the complete A9 allocation mapping.
 * @param allocation_size Size of @p allocation in bytes.
 * @return 0 on success, or -1 with errno set to EINVAL, ENODATA for an unpublished
 * console, or EPROTO for an incompatible or malformed header.
 */
int ape_console_host_attach(struct ape_console_host *console,
			    void *allocation, uint64_t allocation_size);
/**
 * @ingroup ape_service_functions
 *
 * Consume available A9-to-host console bytes.
 *
 * @param console Attached console view.
 * @param buffer Destination for consumed bytes; may be NULL when @p capacity
 * is zero.
 * @param capacity Maximum number of bytes to consume.
 * @return The number of bytes consumed, zero when empty, or -1 with errno set
 * on invalid input or corrupt counters.
 */
ssize_t ape_console_host_read(struct ape_console_host *console,
			      uint8_t *buffer, size_t capacity);
/**
 * @ingroup ape_service_functions
 *
 * Publish bytes to the host-to-A9 console ring without blocking.
 *
 * @param console Attached console view.
 * @param buffer Source bytes; may be NULL when @p count is zero.
 * @param count Number of bytes offered.
 * @return The number of bytes accepted, which may be shorter than @p count
 * when the ring is full, or -1 with errno set on failure.
 */
ssize_t ape_console_host_write(struct ape_console_host *console,
			       const uint8_t *buffer, size_t count);

/**
 * Query unused space in the host-to-A9 console ring.
 *
 * @param console Attached console view.
 * @param available Receives the number of writable bytes.
 * @return 0 on success, or -1 with errno set on failure.
 */
int ape_console_host_tx_available(const struct ape_console_host *console,
				  size_t *available);
/**
 * Test whether the host-to-A9 console ring contains no pending bytes.
 *
 * @param console Attached console view.
 * @param empty Receives true when the ring is empty.
 * @return 0 on success, or -1 with errno set on failure.
 */
int ape_console_host_tx_empty(const struct ape_console_host *console,
			      bool *empty);
/**
 * Test whether A9 Linux is ready to receive console mailbox interrupts.
 *
 * @param console Console view, which may be NULL or unattached.
 * @return true only when the shared IRQ-ready flag is published.
 */
bool ape_console_host_irq_ready(const struct ape_console_host *console);

#endif /* APE_CONSOLE_HOST_H */
