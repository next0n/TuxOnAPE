/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_TERMINAL_H
#define APE_TERMINAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

struct ape_terminal;

/**
 * Create the retained console frontend and optional raw-log backend.
 *
 * The PTY itself is opened later by ape_terminal_open_frontend(). A selected
 * raw log is created or truncated immediately.
 *
 * @param link_path Convenience symlink path, or NULL for the default.
 * @param log_path Raw console-log path, or NULL to disable logging.
 * @return A new terminal object, or NULL with errno set on failure.
 */
struct ape_terminal *ape_terminal_create(const char *link_path,
					 const char *log_path);
/* Configure rotation before capture. The path must outlive the terminal. */
void ape_terminal_limit_log(struct ape_terminal *terminal, const char *path,
			    uint64_t limit);
/**
 * @ingroup ape_service_functions
 *
 * Attach the retained terminal to one validated console generation. Binding
 * requires neither an open PTY nor a configured log.
 *
 * @param terminal Terminal ownership object.
 * @param mapping Base of the complete A9 allocation mapping.
 * @param mapping_size Size of @p mapping in bytes.
 * @return 0 on success, or -1 if the console layout is invalid.
 */
int ape_terminal_bind(struct ape_terminal *terminal, void *mapping,
		      size_t mapping_size);
/**
 * @ingroup ape_service_functions
 *
 * Discard host PTY input queued for the stopped generation.
 *
 * @param terminal Retained terminal, with an optional PTY master.
 * @return 0 on success or if no PTY exists, -1 if flushing fails.
 */
int ape_terminal_discard_input(struct ape_terminal *terminal);

/**
 * @ingroup ape_service_functions
 *
 * Open and configure the PTY frontend and publish its convenience symlink.
 *
 * The terminal must be bound and must not already own a PTY. When invoked via
 * sudo, the slave is assigned to the invoking user.
 *
 * @param terminal Bound terminal ownership object.
 * @return 0 on success, or -1 with errno set on failure.
 */
int ape_terminal_open_frontend(struct ape_terminal *terminal);

/**
 * @ingroup ape_service_functions
 *
 * Drain roughly one shared ring of A9 output per call into the raw log
 * and any open PTY presentation queue.
 *
 * An active diagnostic log captures bytes unchanged and in order, even without
 * a PTY. Rotation bounds retention. A capture error disables logging without
 * stopping console delivery. If a disconnected PTY exceeds its bounded queue,
 * discard its presentation backlog so A9 output can continue.
 * Consumed ring space is reported through @p kick_events after IRQ readiness.
 *
 * @param terminal Terminal with a bound shared console.
 * @param kick_events In/out mailbox bits to be forwarded by the session.
 * @return 1 if bytes were consumed, 0 if idle, or -1 on failure.
 */
int ape_terminal_capture(struct ape_terminal *terminal, uint32_t *kick_events);
/**
 * @ingroup ape_service_functions
 *
 * Compute PTY readiness interests from console space and queued output.
 *
 * @param terminal Bound terminal with an open PTY frontend.
 * @param events Receives POLLIN/POLLOUT bits for the PTY master.
 * @return 0 on success, or -1 on invalid state or corrupt counters.
 */
int ape_terminal_poll_events(struct ape_terminal *terminal, short *events);
/**
 * @ingroup ape_service_functions
 *
 * Transfer PTY data indicated by a poll result without blocking.
 *
 * Input is not read while the host-to-A9 ring is full. Published input adds
 * the console doorbell bit to @p kick_events; the session performs the kick.
 *
 * @param terminal Terminal with a bound shared console.
 * @param revents poll() result for the PTY master descriptor.
 * @param kick_events In/out mailbox bits to be forwarded by the session.
 * @return 0 on success, or -1 on protocol or host I/O failure.
 */
int ape_terminal_handle_master(struct ape_terminal *terminal, short revents,
			       uint32_t *kick_events);
/**
 * @ingroup ape_service_functions
 *
 * Handle PTY-slave close notifications and clear stale exclusivity.
 *
 * @param terminal Terminal with an active inotify watch.
 * @param revents poll() result for ape_terminal_watch_fd().
 * @return 0 on success/no work, or -1 with errno set on failure.
 */
int ape_terminal_handle_watch(struct ape_terminal *terminal, short revents);

/**
 * Return the PTY master descriptor used by the session poll loop.
 *
 * @param terminal Terminal object, which may be NULL.
 * @return Nonnegative descriptor, or -1 when no frontend is open.
 */
int ape_terminal_master_fd(const struct ape_terminal *terminal);
/**
 * Return the PTY lifecycle-watch descriptor used by the session poll loop.
 *
 * @param terminal Terminal object, which may be NULL.
 * @return Nonnegative inotify descriptor, or -1 when unavailable.
 */
int ape_terminal_watch_fd(const struct ape_terminal *terminal);
/**
 * Test whether the terminal owns an open PTY frontend.
 *
 * @param terminal Terminal object, which may be NULL.
 * @return true when the PTY master is open.
 */
bool ape_terminal_frontend_open(const struct ape_terminal *terminal);
/**
 * Test whether A9 Linux is ready for console mailbox interrupts.
 *
 * @param terminal Terminal object, which may be NULL or unbound.
 * @return true only when the current shared console advertises IRQ readiness.
 */
bool ape_terminal_irq_ready(const struct ape_terminal *terminal);
/**
 * Return the current PTY slave path.
 *
 * @param terminal Terminal object, which may be NULL.
 * @return Borrowed object-lifetime string, or NULL for a NULL object. The
 * string is empty before the frontend is opened.
 */
const char *ape_terminal_slave_path(const struct ape_terminal *terminal);
/**
 * Return the configured PTY convenience-link path.
 *
 * @param terminal Terminal object, which may be NULL.
 * @return Borrowed object-lifetime string, or NULL for a NULL object.
 */
const char *ape_terminal_link_path(const struct ape_terminal *terminal);

/**
 * Destroy the PTY, remove its owned symlink, and close its raw log.
 *
 * @param terminal Terminal object to consume, or NULL for a no-op.
 */
void ape_terminal_destroy(struct ape_terminal *terminal);

#endif /* APE_TERMINAL_H */
