// SPDX-License-Identifier: BSD-3-Clause
#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <sys/stat.h>
#include <unistd.h>

#include "ape_record.h"

/* The caller supplies a trusted parent directory for publication. */
int ape_record_open(const char *path, char temporary[PATH_MAX])
{
	int length = snprintf(temporary, PATH_MAX, "%s.tmp.XXXXXX", path);

	if (length < 0 || length >= PATH_MAX) {
		errno = ENAMETOOLONG;
		return -1;
	}
	return mkostemp(temporary, O_CLOEXEC);
}

int ape_record_finish(const char *path, const char *temporary, int fd,
		      int failure, bool sync)
{
	if (!failure && fchmod(fd, 0644))
		failure = errno;
	if (!failure && sync && fsync(fd))
		failure = errno;
	if (close(fd) && !failure)
		failure = errno;
	if (!failure && rename(temporary, path))
		failure = errno;
	if (!failure)
		return 0;
	unlink(temporary);
	errno = failure;
	return -1;
}
