/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_STATUS_H
#define APE_STATUS_H

#include <stdbool.h>
#include <stdint.h>

/** Version of the on-disk APE worker status contract. */
#define APE_STATUS_VERSION 1U

/**
 * @ingroup ape_service_functions
 *
 * Atomically publish the current worker and guest-generation state.
 *
 * A NULL path disables publication.  The resulting file is a line-oriented
 * key/value record intended for the APE Service frontend, not a human log.
 *
 * @param path Destination status-file path, or NULL to disable publication.
 * @param state Stable lifecycle state name.
 * @param generation Current guest generation, or zero before one exists.
 * @param reason Stable transition or failure reason, or NULL for none.
 * @return 0 on success, or -1 with errno set on invalid input or I/O failure.
 */
int ape_status_publish(const char *path, const char *state,
		       uint32_t generation, const char *reason);

/**
 * @ingroup ape_service_functions
 *
 * Atomically publish the terminal worker state and reset evidence.
 *
 * @param path Destination status-file path, or NULL to disable publication.
 * @param state Terminal state, either stopped or failed.
 * @param generation Final guest generation, or zero for a failure before boot.
 * @param reason Stable failure reason, or NULL for none.
 * @param reset_confirmed Whether teardown established A9 reset.
 * @return 0 on success, or -1 with errno set on invalid input or I/O failure.
 */
int ape_status_publish_final(const char *path, const char *state,
			     uint32_t generation, const char *reason,
			     bool reset_confirmed);

#endif /* APE_STATUS_H */
