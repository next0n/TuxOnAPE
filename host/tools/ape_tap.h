/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_TAP_H
#define APE_TAP_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct ape_tap;

/**
 * @ingroup ape_service_functions
 *
 * Create shared Ethernet state and optionally open a persistent TAP backend.
 *
 * Shared queues are initialized even when @p requested_name is NULL, allowing
 * the A9 network driver to observe that the host link is down.
 *
 * @param mapping Base of the complete A9 allocation mapping.
 * @param mapping_size Size of @p mapping in bytes.
 * @param generation Nonzero generation published to the A9.
 * @param requested_name Requested TAP name, an empty string for a kernel-chosen
 * name, or NULL to disable the TAP backend.
 * @return A new retained TAP object, or NULL on failure.
 */
struct ape_tap *ape_tap_create(void *mapping, size_t mapping_size,
			       uint32_t generation,
			       const char *requested_name);
/**
 * @ingroup ape_service_functions
 *
 * Rebind retained TAP state to freshly initialized generation memory.
 *
 * The staged A9 frame is discarded. Read and discard up to one shared-ring
 * budget of host TAP packets. Residual and in-flight host packets can
 * reach the next generation through the retained TAP descriptor.
 *
 * @param tap Retained TAP ownership object.
 * @param mapping Base of the complete A9 allocation mapping.
 * @param mapping_size Size of @p mapping in bytes.
 * @param generation Nonzero replacement generation.
 * @return 0 on success, or -1 on invalid input or backend failure.
 */
int ape_tap_reset(struct ape_tap *tap, void *mapping, size_t mapping_size,
		  uint32_t generation);

/**
 * @ingroup ape_service_functions
 *
 * Drain queued A9 transmit frames toward TAP without blocking.
 *
 * @param tap Active TAP object; a disabled backend is a successful no-op.
 * @param kick_events In/out mailbox bits updated when transmit slots are freed.
 * @return 0 on success or -1 on corrupt shared state or TAP failure.
 */
int ape_tap_drain(struct ape_tap *tap, uint32_t *kick_events);
/**
 * @ingroup ape_service_functions
 *
 * Compute the TAP poll mask from queue space, guest state, and staged output.
 *
 * @param tap TAP object for the current generation.
 * @param events Receives POLLIN/POLLOUT bits; zero when TAP is disabled.
 * @return 0 on success or -1 on invalid input or corrupt shared counters.
 */
int ape_tap_poll_events(struct ape_tap *tap, short *events);
/**
 * @ingroup ape_service_functions
 *
 * Service ready TAP input and output without bypassing queue backpressure.
 *
 * @param tap TAP object for the current generation.
 * @param revents poll() result for ape_tap_fd().
 * @param kick_events In/out mailbox bits for work published to the A9.
 * @return 0 on success or -1 on transport/protocol failure.
 */
int ape_tap_handle(struct ape_tap *tap, short revents,
		   uint32_t *kick_events);
/**
 * @ingroup ape_service_functions
 *
 * Publish permanent host-backend failure to the current A9 generation.
 *
 * @param tap TAP object, which may be NULL or unattached.
 * @param kick_events Optional in/out mailbox bits updated with NET_STATE.
 */
void ape_tap_mark_failed(struct ape_tap *tap, uint32_t *kick_events);

/**
 * Return the TAP descriptor used by the session poll loop.
 *
 * @param tap TAP object, which may be NULL.
 * @return Nonnegative TAP descriptor, or -1 when disabled/unavailable.
 */
int ape_tap_fd(const struct ape_tap *tap);
/**
 * Test whether this object owns an active TAP backend.
 *
 * @param tap TAP object, which may be NULL.
 * @return true when a TAP descriptor is open.
 */
bool ape_tap_enabled(const struct ape_tap *tap);
/**
 * Return the actual TAP interface name.
 *
 * @param tap TAP object, which may be NULL.
 * @return Borrowed object-lifetime string, or NULL for a NULL object. The
 * string is empty when TAP is disabled.
 */
const char *ape_tap_name(const struct ape_tap *tap);

/**
 * Close the TAP descriptor and destroy its ownership object.
 *
 * @param tap TAP object to consume, or NULL for a no-op.
 */
void ape_tap_destroy(struct ape_tap *tap);

#endif /* APE_TAP_H */
