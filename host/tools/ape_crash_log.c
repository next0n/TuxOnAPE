// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>
#include <unistd.h>

#include "ape_log_file.h"
#include "ape_crash_host.h"
#include "ape_crash_log.h"

#define APE_CRASH_LOG_LIMIT (1U << 20)

static const char *crash_type_name(uint32_t type)
{
	return type == APE_CRASH_TYPE_PANIC ? "panic" : "oops";
}

static int rotate_log(const char *path, uint64_t record_size,
		      struct stat *previous, bool *rotated)
{
	char *backup;
	size_t backup_size;

	*rotated = false;
	if (lstat(path, previous)) {
		if (errno == ENOENT)
			return 0;
		return -1;
	}
	if (!S_ISREG(previous->st_mode) || previous->st_nlink != 1 ||
	    previous->st_size < 0) {
		errno = EINVAL;
		return -1;
	}
	if ((uint64_t)previous->st_size < APE_CRASH_LOG_LIMIT &&
	    record_size <= APE_CRASH_LOG_LIMIT -
		(uint64_t)previous->st_size)
		return 0;

	backup_size = strlen(path) + sizeof(".1");
	backup = malloc(backup_size);
	if (!backup)
		return -1;
	snprintf(backup, backup_size, "%s.1", path);
	if (rename(path, backup)) {
		free(backup);
		return -1;
	}
	free(backup);
	*rotated = true;
	return 0;
}

static int append_crash(const char *path,
			const struct ape_crash_snapshot *snapshot)
{
	const struct ape_crash_shared *header = &snapshot->header;
	char comm[sizeof(header->comm) + 1];
	char timestamp[32];
	struct tm broken_down;
	struct stat previous = { 0 };
	time_t now;
	bool rotated;
	int fd;
	int i;

	if (!path)
		return 0;
	if (rotate_log(path, (uint64_t)header->log_length +
		       header->description_length + 2048,
		       &previous, &rotated)) {
		fprintf(stderr, "cannot rotate APE crash log %s: %s\n", path,
			strerror(errno));
		return -1;
	}
	fd = ape_log_file_open(path, 1);
	if (fd < 0) {
		fprintf(stderr, "cannot open APE crash log %s: %s\n", path,
			strerror(errno));
		return -1;
	}
	if (rotated &&
	    ((geteuid() == 0 && fchown(fd, previous.st_uid, previous.st_gid)) ||
	     fchmod(fd, previous.st_mode & 0777)))
		goto fail;
	now = time(NULL);
	if (!gmtime_r(&now, &broken_down) ||
	    !strftime(timestamp, sizeof(timestamp), "%Y-%m-%dT%H:%M:%SZ",
		      &broken_down))
		strcpy(timestamp, "unknown-time");
	memcpy(comm, header->comm, sizeof(header->comm));
	comm[sizeof(header->comm)] = '\0';
	if (dprintf(fd,
		    "\n=== APE Linux crash %s ===\n"
		    "type: %s\n"
		    "generation: %" PRIu32 "\n"
		    "sequence: %" PRIu32 "\n"
		    "cpu: %" PRIu32 "\n"
		    "pid: %" PRIu32 "\n"
		    "comm: %s\n"
		    "uptime: %" PRIu64 " seconds\n"
		    "flags: 0x%08" PRIx32 "\n"
		    "description: %.*s\n",
		    timestamp, crash_type_name(header->type),
		    header->generation, header->sequence, header->cpu,
		    header->pid, comm,
		    (uint64_t)header->uptime_seconds_high << 32 |
			header->uptime_seconds_low,
		    header->flags, (int)header->description_length,
		    snapshot->description) < 0)
		goto fail;
	if (header->flags & APE_CRASH_FLAG_REGISTERS_VALID) {
		if (dprintf(fd, "register source: %s\n",
			    header->flags & APE_CRASH_FLAG_REGISTERS_FROM_OOPS ?
				"preceding oops" : "unconsumed die context") < 0)
			goto fail;
		for (i = 0; i < 18; i++) {
			if (dprintf(fd, "r%-2d=%08" PRIx32 "%c", i,
				    header->registers[i],
				    (i % 4 == 3 || i == 17) ? '\n' : ' ') < 0)
				goto fail;
		}
		if (dprintf(fd,
			    "die_error=%08" PRIx32 " trap=%" PRIu32
			    " signal=%" PRIu32 "\n",
			    header->die_error, header->trap,
			    header->signal) < 0)
			goto fail;
	}
	if (dprintf(fd, "--- kernel log (%" PRIu32 " bytes) ---\n",
		    header->log_length) < 0 ||
	    ape_write_all(fd, (const uint8_t *)snapshot->log,
		      header->log_length, NULL) ||
	    (header->log_length &&
	     snapshot->log[header->log_length - 1] != '\n' &&
	     ape_write_all(fd, (const uint8_t *)"\n", 1, NULL)) ||
	    dprintf(fd, "=== end APE Linux crash ===\n") < 0 || fsync(fd))
		goto fail;
	if (close(fd))
		return -1;
	return 0;

fail:
	fprintf(stderr, "cannot write APE crash log %s: %s\n", path,
		strerror(errno));
	close(fd);
	return -1;
}

int ape_crash_log_process(struct ape_crash_host *crash,
			  struct ape_crash_snapshot *snapshot,
			  const char *path)
{
	int result;

	result = ape_crash_host_snapshot(crash, snapshot);
	if (result < 0) {
		if (errno == EAGAIN)
			return 0;
		fprintf(stderr, "invalid APE Linux crash record: %s\n",
			strerror(errno));
		return -1;
	}
	if (!result)
		return 0;
	fprintf(stderr,
		"APE Linux %s: generation %" PRIu32 ", sequence %" PRIu32
		", pid %" PRIu32 " (%.*s): %.*s\n",
		crash_type_name(snapshot->header.type),
		snapshot->header.generation, snapshot->header.sequence,
		snapshot->header.pid, (int)sizeof(snapshot->header.comm),
		(const char *)snapshot->header.comm,
		(int)snapshot->header.description_length,
		snapshot->description);
	if (append_crash(path, snapshot) && snapshot->header.log_length)
		fwrite(snapshot->log, 1, snapshot->header.log_length, stderr);
	else if (!path && snapshot->header.log_length)
		fwrite(snapshot->log, 1, snapshot->header.log_length, stderr);
	return snapshot->header.type == APE_CRASH_TYPE_PANIC ? 1 : 0;
}
