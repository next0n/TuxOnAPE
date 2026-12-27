// SPDX-License-Identifier: BSD-3-Clause
#ifndef APE_LOG_FILE_H
#define APE_LOG_FILE_H

#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* Callers choose a trusted parent directory. Validate the opened leaf
 * before writing or truncating it. O_NONBLOCK avoids waiting on a FIFO.
 */
static inline int ape_log_file_open(const char *path, int append)
{
	struct stat info;
	int fd;
	int error;

	fd = open(path, O_WRONLY | O_CREAT | O_CLOEXEC | O_NOFOLLOW |
		  O_NONBLOCK | (append ? O_APPEND : 0), 0644);
	if (fd < 0)
		return -1;
	if (fstat(fd, &info))
		error = errno;
	else if (!S_ISREG(info.st_mode) || info.st_nlink != 1)
		error = EINVAL;
	else if (!append && ftruncate(fd, 0))
		error = errno;
	else
		return fd;
	close(fd);
	errno = error;
	return -1;
}

#define APE_CONSOLE_LOG_LIMIT (UINT64_C(8) * 1024 * 1024)

static inline int ape_log_rotate(const char *path, int *fd)
{
	struct stat previous;
	size_t length = strlen(path) + sizeof(".1");
	char *backup;
	int result;
	int error;

	if (fstat(*fd, &previous))
		return -1;
	backup = malloc(length);
	if (!backup)
		return -1;
	snprintf(backup, length, "%s.1", path);
	result = rename(path, backup);
	error = errno;
	free(backup);
	if (result) {
		errno = error;
		return -1;
	}
	close(*fd);
	*fd = ape_log_file_open(path, 0);
	if (*fd < 0)
		return -1;
	return fchmod(*fd, previous.st_mode & 0777);
}

static inline int ape_write_all(int fd, const uint8_t *buffer, size_t count,
				const volatile sig_atomic_t *cancelled)
{
	ssize_t written;

	while (count && (!cancelled || !*cancelled)) {
		written = write(fd, buffer, count);
		if (written < 0 && errno == EINTR)
			continue;
		if (written <= 0)
			return -1;
		buffer += written;
		count -= written;
	}
	return 0;
}

#endif
