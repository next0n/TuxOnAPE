// SPDX-License-Identifier: BSD-3-Clause

#include "ape_attach_test.h"
#include "ape_crash_host.h"
#include "ape_crash_log.h"

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

static int fail(const char *message)
{
	fprintf(stderr, "ape-crash-selftest: %s\n", message);
	return EXIT_FAILURE;
}

static int test_persistence_fallback(struct ape_crash_host *crash,
				     struct ape_crash_snapshot *snapshot,
				     struct ape_crash_shared *shared)
{
	char directory[] = "/tmp/ape-crash-log-test.XXXXXX";
	char contents[1024];
	const char *oops_tail;
	const char *panic_tail;
	FILE *capture = NULL;
	int stderr_fd = -1;
	int oops_result;
	int panic_result;
	int ret = -1;
	size_t bytes;

	/* A directory cannot be used as the persistent log file. */
	if (!mkdtemp(directory))
		return -1;
	capture = tmpfile();
	if (!capture)
		goto out;
	stderr_fd = dup(STDERR_FILENO);
	if (stderr_fd < 0 || fflush(stderr) ||
	    dup2(fileno(capture), STDERR_FILENO) < 0)
		goto out;

	shared->log_length = 12;
	shared->type = APE_CRASH_TYPE_OOPS;
	__atomic_store_n(&shared->sequence, 6, __ATOMIC_RELEASE);
	oops_result = ape_crash_log_process(crash, snapshot, directory);
	shared->type = APE_CRASH_TYPE_PANIC;
	__atomic_store_n(&shared->sequence, 8, __ATOMIC_RELEASE);
	panic_result = ape_crash_log_process(crash, snapshot, directory);
	if (fflush(stderr) || fseek(capture, 0, SEEK_SET))
		goto out;
	bytes = fread(contents, 1, sizeof(contents) - 1, capture);
	contents[bytes] = '\0';
	oops_tail = strstr(contents, "kernel tail\n");
	panic_tail = oops_tail ? strstr(oops_tail + 1, "kernel tail\n") : NULL;
	if (oops_result == 0 && panic_result == 1 && oops_tail && panic_tail &&
	    strstr(contents, "cannot rotate APE crash log"))
		ret = 0;
out:
	if (stderr_fd >= 0) {
		if (dup2(stderr_fd, STDERR_FILENO) < 0)
			ret = -1;
		close(stderr_fd);
	}
	if (capture)
		fclose(capture);
	if (rmdir(directory))
		ret = -1;
	return ret;
}

int main(void)
{
	struct ape_crash_snapshot *snapshot;
	struct ape_crash_host crash = { 0 };
	struct ape_crash_shared *shared;
	uint8_t *memory;
	int ret;

	memory = calloc(1, APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE);
	snapshot = calloc(1, sizeof(*snapshot));
	if (!memory || !snapshot)
		return fail("allocation failed");
	if (ape_crash_host_initialize(memory,
		APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE, 7) ||
	    ape_crash_host_attach(&crash, memory,
		APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE))
		return fail("initialization failed");

	shared = (void *)(memory + APE_CRASH_OFFSET);
	shared->sequence = 1;
	errno = 0;
	if (ape_crash_host_snapshot(&crash, snapshot) != -1 || errno != EAGAIN)
		return fail("in-progress crash publication was accepted");
	shared->type = APE_CRASH_TYPE_PANIC;
	shared->flags = APE_CRASH_FLAG_DESCRIPTION_VALID |
		APE_CRASH_FLAG_LOG_VALID | APE_CRASH_FLAG_REGISTERS_VALID;
	shared->cpu = 0;
	shared->pid = 42;
	shared->reason = 1;
	shared->description_length = 10;
	shared->log_length = 12;
	shared->registers[15] = 0x81001234;
	memcpy(memory + APE_CRASH_OFFSET + APE_CRASH_DESCRIPTION_OFFSET,
	       "test panic", 10);
	memcpy(memory + APE_CRASH_OFFSET + APE_CRASH_LOG_OFFSET,
	       "kernel tail\n", 12);
	__atomic_store_n(&shared->sequence, 2, __ATOMIC_RELEASE);

	{
		uint32_t valid_flags = shared->flags;

		shared->flags = valid_flags | (1U << 31);
		if (ape_crash_host_snapshot(&crash, snapshot) != -1 || errno != EPROTO)
			return fail("unknown crash flags were accepted");
		shared->flags = APE_CRASH_FLAG_REGISTERS_FROM_OOPS;
		if (ape_crash_host_snapshot(&crash, snapshot) != -1 || errno != EPROTO)
			return fail("inconsistent crash flags were accepted");
		shared->flags = valid_flags & ~APE_CRASH_FLAG_LOG_VALID;
		if (ape_crash_host_snapshot(&crash, snapshot) != -1 || errno != EPROTO)
			return fail("length without log validity was accepted");
		shared->flags = valid_flags;
	}
	shared->generation = 6;
	if (ape_crash_host_snapshot(&crash, snapshot) != -1 || errno != EPROTO)
		return fail("stale generation was accepted");
	shared->generation = 7;
	ret = ape_crash_host_snapshot(&crash, snapshot);
	if (ret != 1 || snapshot->header.generation != 7 ||
	    snapshot->header.pid != 42 ||
	    snapshot->header.registers[15] != 0x81001234 ||
	    strcmp(snapshot->description, "test panic") ||
	    strcmp(snapshot->log, "kernel tail\n"))
		return fail("published crash snapshot was not preserved");
	if (ape_crash_host_snapshot(&crash, snapshot) != 0)
		return fail("snapshot was reported twice");

	shared->sequence = 3;
	shared->log_length = APE_CRASH_LOG_SIZE + 1;
	__atomic_store_n(&shared->sequence, 4, __ATOMIC_RELEASE);
	errno = 0;
	if (ape_crash_host_snapshot(&crash, snapshot) != -1 ||
	    errno != EPROTO)
		return fail("oversized crash log was accepted");
	if (test_persistence_fallback(&crash, snapshot, shared))
		return fail("log failure lost fallback output or changed the crash result");

	CHECK_CHANNEL_HEADER(shared,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	EXPECT_BAD_HEADER(shared->generation, 0,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	EXPECT_BAD_HEADER(shared->description_offset, 0,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	EXPECT_BAD_HEADER(shared->description_size, 0,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	EXPECT_BAD_HEADER(shared->log_offset, 0,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	EXPECT_BAD_HEADER(shared->log_size, 0,
		ape_crash_host_attach(&crash, memory,
			APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE));
	free(snapshot);
	free(memory);
	puts("ape-crash-selftest: passed");
	return EXIT_SUCCESS;
}
