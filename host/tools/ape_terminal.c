// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/inotify.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <termios.h>
#include <unistd.h>

#include "ape_log_file.h"
#include "ape_console_host.h"
#include "ape_linux.h"
#include "ape_terminal.h"

#define APE_PTY_DEFAULT_LINK "run/ape-console"
#define APE_PTY_QUEUE_INITIAL 4096U
#define APE_PTY_QUEUE_LIMIT (1U << 20)

struct ape_byte_queue {
	uint8_t *data;
	size_t offset;
	size_t length;
	size_t capacity;
};

struct ape_terminal {
	struct ape_console_host console;
	struct ape_byte_queue output;
	char *link_path;
	char slave_path[128];
	int master_fd;
	int keeper_fd;
	int watch_fd;
	int log_fd;
	const char *log_path;
	uint64_t log_limit;
	uint64_t log_size;
	bool link_created;
	bool previous_cr;
	bool bound;
};

void ape_terminal_limit_log(struct ape_terminal *terminal, const char *path,
			    uint64_t limit)
{
	terminal->log_path = path;
	terminal->log_limit = limit;
}

static int capture_log(struct ape_terminal *terminal, const uint8_t *input,
		       size_t count)
{
	if (terminal->log_fd < 0)
		return 0;
	if (terminal->log_limit && count > terminal->log_limit - terminal->log_size) {
		if (ape_log_rotate(terminal->log_path, &terminal->log_fd))
			return -1;
		terminal->log_size = 0;
	}
	if (ape_write_all(terminal->log_fd, input, count, NULL))
		return -1;
	terminal->log_size += count;
	return 0;
}

static int pty_link_create(const char *link_path, const char *slave_path)
{
	struct stat status;

	if (!lstat(link_path, &status)) {
		if (!S_ISLNK(status.st_mode)) {
			fprintf(stderr, "%s exists and is not a symlink\n", link_path);
			return -1;
		}
		if (unlink(link_path)) {
			fprintf(stderr, "cannot replace %s: %s\n", link_path,
				strerror(errno));
			return -1;
		}
	} else if (errno != ENOENT) {
		fprintf(stderr, "cannot inspect %s: %s\n", link_path,
			strerror(errno));
		return -1;
	}
	if (symlink(slave_path, link_path)) {
		fprintf(stderr, "cannot create %s: %s\n", link_path,
			strerror(errno));
		return -1;
	}
	return 0;
}

static void pty_link_remove(const char *link_path, const char *slave_path)
{
	char target[128];
	ssize_t length;

	length = readlink(link_path, target, sizeof(target) - 1);
	if (length < 0)
		return;
	target[length] = '\0';
	if (!strcmp(target, slave_path))
		unlink(link_path);
}

static int pty_assign_invoking_user(int slave_fd)
{
	const char *uid_text = getenv("SUDO_UID");
	const char *gid_text = getenv("SUDO_GID");
	unsigned long uid_value;
	unsigned long gid_value;
	char *end;

	if (geteuid() || !uid_text || !gid_text)
		return 0;
	errno = 0;
	uid_value = strtoul(uid_text, &end, 10);
	if (errno || *end || uid_value > UINT32_MAX)
		return -1;
	errno = 0;
	gid_value = strtoul(gid_text, &end, 10);
	if (errno || *end || gid_value > UINT32_MAX)
		return -1;
	if (fchown(slave_fd, (uid_t)uid_value, (gid_t)gid_value) ||
	    fchmod(slave_fd, S_IRUSR | S_IWUSR))
		return -1;
	return 0;
}

static int queue_reserve(struct ape_byte_queue *queue, size_t extra)
{
	uint8_t *new_data;
	size_t required;
	size_t capacity;

	if (extra > APE_PTY_QUEUE_LIMIT - queue->length)
		return -1;
	if (queue->offset + queue->length + extra <= queue->capacity)
		return 0;
	if (queue->length + extra <= queue->capacity) {
		memmove(queue->data, queue->data + queue->offset, queue->length);
		queue->offset = 0;
		return 0;
	}

	required = queue->length + extra;
	capacity = queue->capacity ? queue->capacity : APE_PTY_QUEUE_INITIAL;
	while (capacity < required && capacity < APE_PTY_QUEUE_LIMIT)
		capacity *= 2;
	if (capacity > APE_PTY_QUEUE_LIMIT)
		capacity = APE_PTY_QUEUE_LIMIT;
	if (capacity < required)
		return -1;
	new_data = malloc(capacity);
	if (!new_data)
		return -1;
	if (queue->length)
		memcpy(new_data, queue->data + queue->offset, queue->length);
	free(queue->data);
	queue->data = new_data;
	queue->offset = 0;
	queue->capacity = capacity;
	return 0;
}

static int pty_flush_output(struct ape_terminal *terminal)
{
	struct ape_byte_queue *queue = &terminal->output;
	ssize_t written;

	while (queue->length) {
		written = write(terminal->master_fd,
				queue->data + queue->offset, queue->length);
		if (written < 0 && errno == EINTR)
			continue;
		if (written < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
			return 0;
		if (written < 0 && errno == EIO)
			return 0;
		if (written <= 0)
			return -1;
		queue->offset += written;
		queue->length -= written;
	}
	queue->offset = 0;
	return 0;
}

struct ape_terminal *ape_terminal_create(const char *link_path,
					 const char *log_path)
{
	struct ape_terminal *terminal;

	terminal = calloc(1, sizeof(*terminal));
	if (!terminal)
		return NULL;
	terminal->master_fd = -1;
	terminal->keeper_fd = -1;
	terminal->watch_fd = -1;
	terminal->log_fd = -1;
	terminal->link_path = strdup(link_path ? link_path :
				     APE_PTY_DEFAULT_LINK);
	if (!terminal->link_path)
		goto fail;
	if (log_path) {
		terminal->log_fd = ape_log_file_open(log_path, 0);
		if (terminal->log_fd < 0) {
			fprintf(stderr, "cannot open console log %s: %s\n",
				log_path, strerror(errno));
			goto fail;
		}
	}
	return terminal;

fail:
	ape_terminal_destroy(terminal);
	return NULL;
}

int ape_terminal_bind(struct ape_terminal *terminal, void *mapping,
		      size_t mapping_size)
{
	if (!terminal || !mapping) {
		errno = EINVAL;
		return -1;
	}
	if (ape_console_host_attach(&terminal->console, mapping, mapping_size)) {
		int error = errno;

		fprintf(stderr, "invalid shared console header\n");
		errno = error;
		return -1;
	}
	terminal->bound = true;
	return 0;
}

int ape_terminal_discard_input(struct ape_terminal *terminal)
{
	if (!terminal || terminal->master_fd < 0)
		return 0;
	if (!tcflush(terminal->master_fd, TCIFLUSH))
		return 0;
	fprintf(stderr, "cannot discard old PTY input: %s\n", strerror(errno));
	return -1;
}

int ape_terminal_open_frontend(struct ape_terminal *terminal)
{
	struct termios attributes;

	if (!terminal || !terminal->bound || terminal->master_fd >= 0) {
		errno = EINVAL;
		return -1;
	}
	terminal->master_fd = posix_openpt(O_RDWR | O_NOCTTY | O_NONBLOCK |
					   O_CLOEXEC);
	if (terminal->master_fd < 0 || grantpt(terminal->master_fd) ||
	    unlockpt(terminal->master_fd) ||
	    ptsname_r(terminal->master_fd, terminal->slave_path,
		      sizeof(terminal->slave_path))) {
		fprintf(stderr, "cannot create PTY: %s\n", strerror(errno));
		return -1;
	}
	terminal->keeper_fd = open(terminal->slave_path,
				   O_RDWR | O_NOCTTY | O_CLOEXEC);
	if (terminal->keeper_fd < 0) {
		fprintf(stderr, "cannot open PTY slave: %s\n", strerror(errno));
		return -1;
	}
	if (pty_assign_invoking_user(terminal->keeper_fd)) {
		fprintf(stderr, "cannot assign PTY to invoking user: %s\n",
			strerror(errno));
		return -1;
	}
	if (tcgetattr(terminal->keeper_fd, &attributes)) {
		fprintf(stderr, "cannot read PTY attributes: %s\n",
			strerror(errno));
		return -1;
	}
	cfmakeraw(&attributes);
	attributes.c_cflag |= CLOCAL | CREAD;
	if (tcsetattr(terminal->keeper_fd, TCSANOW, &attributes)) {
		fprintf(stderr, "cannot configure PTY: %s\n", strerror(errno));
		return -1;
	}
	/* Screen does not clear TIOCEXCL when its last window is killed. */
	terminal->watch_fd = inotify_init1(IN_NONBLOCK | IN_CLOEXEC);
	if (terminal->watch_fd < 0 ||
	    inotify_add_watch(terminal->watch_fd, terminal->slave_path,
			      IN_CLOSE) < 0) {
		fprintf(stderr, "cannot watch PTY frontend: %s\n",
			strerror(errno));
		return -1;
	}
	if (pty_link_create(terminal->link_path, terminal->slave_path))
		return -1;
	terminal->link_created = true;
	return 0;
}

int ape_terminal_capture(struct ape_terminal *terminal, uint32_t *kick_events)
{
	uint8_t input[512];
	size_t index;
	ssize_t count;
	size_t captured = 0;
	bool consumed = false;

	if (!terminal || !terminal->bound ||
	    !kick_events) {
		errno = EINVAL;
		return -1;
	}
	while (captured < APE_LINUX_CONSOLE_RING_SIZE) {
		count = ape_console_host_read(&terminal->console, input,
					      sizeof(input));
		if (count < 0)
			return -1;
		if (!count)
			break;
		consumed = true;
		captured += (size_t)count;
		if (capture_log(terminal, input, (size_t)count)) {
			fprintf(stderr, "cannot write console log: %s\n",
				strerror(errno));
			if (!terminal->log_limit)
				return -1;
			if (terminal->log_fd >= 0)
				close(terminal->log_fd);
			terminal->log_fd = -1;
		}
		if (terminal->master_fd < 0)
			continue;
		/* A serial terminal needs CRLF, while earlycon emits bare LF. */
		if (queue_reserve(&terminal->output, (size_t)count * 2U)) {
			/* Drop PTY backlog independently of bounded diagnostic capture. */
			terminal->output.offset = 0;
			terminal->output.length = 0;
			terminal->previous_cr = false;
			if (queue_reserve(&terminal->output,
					  (size_t)count * 2U))
				return -1;
		}
		for (index = 0; index < (size_t)count; index++) {
			if (input[index] == '\n' && !terminal->previous_cr)
				terminal->output.data[terminal->output.offset +
					terminal->output.length++] = '\r';
			terminal->output.data[terminal->output.offset +
				terminal->output.length++] = input[index];
			terminal->previous_cr = input[index] == '\r';
		}
	}
	if (consumed && ape_console_host_irq_ready(&terminal->console))
		*kick_events |= APE_LINUX_MBOX_CONSOLE_RX;
	if (terminal->master_fd >= 0 && pty_flush_output(terminal))
		return -1;
	return consumed;
}

int ape_terminal_poll_events(struct ape_terminal *terminal, short *events)
{
	size_t available;

	if (!terminal || !terminal->bound || terminal->master_fd < 0 || !events) {
		errno = EINVAL;
		return -1;
	}
	if (ape_console_host_tx_available(&terminal->console, &available))
		return -1;
	*events = available ? POLLIN : 0;
	if (terminal->output.length)
		*events |= POLLOUT;
	return 0;
}

int ape_terminal_handle_master(struct ape_terminal *terminal, short revents,
			       uint32_t *kick_events)
{
	uint8_t input[256];
	size_t available;
	ssize_t count;
	ssize_t queued;

	if (!terminal || !kick_events) {
		errno = EINVAL;
		return -1;
	}
	if ((revents & POLLOUT) && pty_flush_output(terminal))
		return -1;
	if (!(revents & POLLIN))
		return 0;
	if (ape_console_host_tx_available(&terminal->console, &available))
		return -1;
	if (!available)
		return 0;
	if (available > sizeof(input))
		available = sizeof(input);
	count = read(terminal->master_fd, input, available);
	if (count < 0 && (errno == EAGAIN || errno == EIO || errno == EINTR))
		return 0;
	if (count <= 0)
		return 0;
	queued = ape_console_host_write(&terminal->console, input, count);
	if (queued != count)
		return -1;
	*kick_events |= APE_LINUX_MBOX_CONSOLE_RX;
	return 0;
}

int ape_terminal_handle_watch(struct ape_terminal *terminal, short revents)
{
	uint8_t buffer[4096]
		__attribute__((aligned(__alignof__(struct inotify_event))));
	ssize_t count;

	if (!terminal || terminal->watch_fd < 0) {
		errno = EINVAL;
		return -1;
	}
	if (!(revents & POLLIN))
		return 0;
	count = read(terminal->watch_fd, buffer, sizeof(buffer));
	if (count < 0 && errno != EAGAIN) {
		fprintf(stderr, "PTY watch read failed: %s\n", strerror(errno));
		return -1;
	}
	if (count > 0 && ioctl(terminal->keeper_fd, TIOCNXCL) < 0) {
		fprintf(stderr, "cannot release PTY exclusivity: %s\n",
			strerror(errno));
		return -1;
	}
	return 0;
}

int ape_terminal_master_fd(const struct ape_terminal *terminal)
{
	return terminal ? terminal->master_fd : -1;
}

int ape_terminal_watch_fd(const struct ape_terminal *terminal)
{
	return terminal ? terminal->watch_fd : -1;
}

bool ape_terminal_frontend_open(const struct ape_terminal *terminal)
{
	return terminal && terminal->master_fd >= 0;
}

bool ape_terminal_irq_ready(const struct ape_terminal *terminal)
{
	return terminal && terminal->bound &&
		ape_console_host_irq_ready(&terminal->console);
}

const char *ape_terminal_slave_path(const struct ape_terminal *terminal)
{
	return terminal ? terminal->slave_path : NULL;
}

const char *ape_terminal_link_path(const struct ape_terminal *terminal)
{
	return terminal ? terminal->link_path : NULL;
}

void ape_terminal_destroy(struct ape_terminal *terminal)
{
	if (!terminal)
		return;
	if (terminal->link_created)
		pty_link_remove(terminal->link_path, terminal->slave_path);
	if (terminal->watch_fd >= 0)
		close(terminal->watch_fd);
	if (terminal->keeper_fd >= 0)
		close(terminal->keeper_fd);
	if (terminal->master_fd >= 0)
		close(terminal->master_fd);
	if (terminal->log_fd >= 0)
		close(terminal->log_fd);
	free(terminal->output.data);
	free(terminal->link_path);
	free(terminal);
}
