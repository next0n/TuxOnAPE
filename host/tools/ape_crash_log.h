/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_CRASH_LOG_H
#define APE_CRASH_LOG_H

struct ape_crash_host;
struct ape_crash_snapshot;

/**
 * @ingroup ape_service_functions
 *
 * Classify and report one previously unseen stable crash record.
 *
 * When @p path is non-NULL, the record is appended with bounded rotation and
 * fsync. A persistence failure is reported and the kernel log is written to
 * stderr as a fallback.
 *
 * @param crash Attached crash view with duplicate-tracking state.
 * @param snapshot Scratch destination for the copied record.
 * @param path Optional persistent log path; NULL selects stderr only.
 * @return 1 for a newly observed panic, 0 for no record or an oops, or -1 for
 * an invalid shared record.
 */
int ape_crash_log_process(struct ape_crash_host *crash,
			  struct ape_crash_snapshot *snapshot,
			  const char *path);

#endif /* APE_CRASH_LOG_H */
