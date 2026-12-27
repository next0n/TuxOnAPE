/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_SESSION_H
#define APE_SESSION_H

#include <stdint.h>

/** @ingroup ape_service_functions
 * Immutable policy for one monitor or Linux session owned by apectl. */
struct ape_session_options {
	/** Required A9 boot-monitor image path. */
	const char *monitor_path;
	/** Required ARM zImage path. */
	const char *kernel_path;
	/** Required guest device-tree blob path. */
	const char *dtb_path;
	/** Optional initramfs path, or NULL. */
	const char *initrd_path;
	/** Optional kernel command line replacing the DT default, or NULL. */
	const char *command_line;
	/** Optional path whose creation permits the first A9 boot, or NULL. */
	const char *start_gate_path;
	/** Optional raw console-log path, or NULL to disable logging. */
	const char *console_log_path;
	/** Maximum current console log size, or zero for unlimited capture. */
	uint64_t console_log_limit;
	/** Optional PTY convenience-link path, or NULL for the default. */
	const char *console_link_path;
	/** Optional TAP name, or NULL to disable the host network backend. */
	const char *tap_name;
	/** Optional NFS export path published in the guest DT, or NULL. */
	const char *nfs_export_path;
	/** Optional NFS-root export path published in the guest DT, or NULL. */
	const char *nfs_root_path;
	/** Optional persistent crash-log path, or NULL for stderr only. */
	const char *crash_log_path;
	/** Optional atomic worker-status record, or NULL to disable publication. */
	const char *status_path;
	/** Optional atomic runtime-metrics record, or NULL to disable publication. */
	const char *metrics_path;
	/** Requested A9 allocation size in bytes. */
	uint64_t ram_size;
};

/**
 * @ingroup ape_service_functions
 *
 * Run one exclusive A9 session under apectl ownership.
 *
 * The function acquires the device and allocation, loads the images, creates
 * persistent PTY/TAP frontends, and owns reset and orderly shutdown until it
 * returns. @p options is borrowed and must remain valid for the whole call.
 *
 * @param options Complete immutable session policy.
 * @return EXIT_SUCCESS after orderly shutdown, APE_GUEST_CRASH_EXIT after a
 * persisted guest panic, or EXIT_FAILURE on setup or transport failure.
 */
int ape_session_run(const struct ape_session_options *options);

#endif /* APE_SESSION_H */
