// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <limits.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

#include "ape_record.h"
#include "ape_status.h"

static int reason_valid(const char *value)
{
	const unsigned char *cursor = (const unsigned char *)value;

	if (!value)
		return 1;
	for (; *cursor; cursor++) {
		if ((*cursor >= 'a' && *cursor <= 'z') ||
		    (*cursor >= '0' && *cursor <= '9') || *cursor == '-')
			continue;
		return 0;
	}
	return 1;
}

static int publish(const char *path, const char *state, uint32_t generation,
		   const char *reason, const char *reset)
{
	char temporary[PATH_MAX];
	int saved_errno = 0;
	int fd;
	int write_failed;
	bool terminal;
	bool active;

	if (!path)
		return 0;
	if (!*path || !state || !reason_valid(reason)) {
		errno = EINVAL;
		return -1;
	}
	terminal = !strcmp(state, "stopped") || !strcmp(state, "failed");
	active = !strcmp(state, "initializing") || !strcmp(state, "backends-ready") ||
		 !strcmp(state, "monitor-ready") || !strcmp(state, "running") ||
		 !strcmp(state, "rebooting") || !strcmp(state, "stopping");
	if ((!terminal && !active) || (reset && !terminal) ||
	    (!generation && strcmp(state, "initializing") && strcmp(state, "failed"))) {
		errno = EINVAL;
		return -1;
	}
	fd = ape_record_open(path, temporary);
	if (fd < 0)
		return -1;
	write_failed = dprintf(fd, "version=%u\npid=%ld\nstate=%s\ngeneration=%u\n"
		    "reason=%s\n%s%s%s", APE_STATUS_VERSION, (long)getpid(), state,
		    generation, reason ? reason : "", reset ? "reset=" : "",
		    reset ? reset : "", reset ? "\n" : "") < 0;
	if (write_failed)
		saved_errno = errno;
	return ape_record_finish(path, temporary, fd, saved_errno, true);
}


int ape_status_publish(const char *path, const char *state,
		       uint32_t generation, const char *reason)
{
	return publish(path, state, generation, reason, NULL);
}

int ape_status_publish_final(const char *path, const char *state,
			     uint32_t generation, const char *reason,
			     bool reset_confirmed)
{
	return publish(path, state, generation, reason,
		       reset_confirmed ? "confirmed" : "unknown");
}
