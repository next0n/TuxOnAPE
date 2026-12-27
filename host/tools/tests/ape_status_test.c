// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "ape_status.h"

static int fail(const char *message)
{
	fprintf(stderr, "ape-status-selftest: %s\n", message);
	return EXIT_FAILURE;
}

int main(int argc, char **argv)
{
	char directory[] = "/tmp/ape-status-test.XXXXXX";
	char path[sizeof(directory) + 16];
	char obsolete_temporary[sizeof(path) + 32];
	char sentinel[sizeof(directory) + 16];
	char record[256];
	FILE *stream;
	size_t length;

	if (argc == 3) {
		if (strcmp(argv[2], "confirmed") && strcmp(argv[2], "unknown"))
			return fail("invalid reset fixture request");
		if (ape_status_publish_final(argv[1], "failed", 7, "guest-crash",
					     !strcmp(argv[2], "confirmed")))
			return fail("cannot publish terminal fixture");
		printf("%ld\n", (long)getpid());
		return EXIT_SUCCESS;
	}
	if (argc != 1)
		return fail("unexpected arguments");
	if (!mkdtemp(directory))
		return fail("cannot create temporary directory");
	snprintf(path, sizeof(path), "%s/status", directory);
	snprintf(sentinel, sizeof(sentinel), "%s/sentinel", directory);
	snprintf(obsolete_temporary, sizeof(obsolete_temporary), "%s.tmp.%ld",
		 path, (long)getpid());
	stream = fopen(sentinel, "w");
	if (!stream || fputs("untouched", stream) == EOF || fclose(stream) ||
	    symlink(sentinel, obsolete_temporary))
		return fail("cannot set up obsolete temporary-name fixture");
	if (ape_status_publish(path, "running", 7, NULL))
		return fail("cannot publish status");
	stream = fopen(sentinel, "r");
	if (!stream || !fgets(record, sizeof(record), stream) ||
	    strcmp(record, "untouched") || fclose(stream))
		return fail("publication changed a pre-existing temporary link target");
	stream = fopen(path, "r");
	if (!stream)
		return fail("cannot read status");
	length = fread(record, 1, sizeof(record) - 1, stream);
	record[length] = '\0';
	fclose(stream);
	if (!strstr(record, "version=1\n") ||
	    !strstr(record, "state=running\n") ||
	    !strstr(record, "generation=7\n") ||
	    !strstr(record, "reason=\n"))
		return fail("published record is incomplete");
	if (ape_status_publish(path, "failed", 7, "guest-crash") ||
	    (stream = fopen(path, "r")) == NULL)
		return fail("cannot replace status");
	length = fread(record, 1, sizeof(record) - 1, stream);
	record[length] = '\0';
	fclose(stream);
	if (!strstr(record, "state=failed\n") ||
	    !strstr(record, "reason=guest-crash\n"))
		return fail("replacement record is stale");
	errno = 0;
	if (!ape_status_publish(path, "bad state", 0, NULL) || errno != EINVAL)
		return fail("invalid state was accepted");
	if (!ape_status_publish_final(path, "running", 7, NULL, true) || errno != EINVAL)
		return fail("nonterminal reset evidence was accepted");
	unlink(path);
	unlink(obsolete_temporary);
	unlink(sentinel);
	rmdir(directory);
	puts("ape-status-selftest: passed");
	return EXIT_SUCCESS;
}
