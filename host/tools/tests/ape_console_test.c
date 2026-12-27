// SPDX-License-Identifier: BSD-3-Clause

#include "ape_console_host.h"
#include "ape_terminal.h"

#include <assert.h>
#include <fcntl.h>
#include <poll.h>
#include <sys/ioctl.h>
#include <sys/stat.h>
#include <unistd.h>

#include <ape_linux.h>
#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int fail(const char *message)
{
	fprintf(stderr, "ape-console-selftest: %s\n", message);
	return EXIT_FAILURE;
}

static void check_reattachment(void *memory, size_t size)
{
	char directory[] = "/tmp/ape-pty-test.XXXXXX";
	char link[sizeof(directory) + 16];
	struct ape_terminal *terminal;
	struct pollfd watch;
	int client;

	assert(mkdtemp(directory));
	snprintf(link, sizeof(link), "%s/console", directory);
	terminal = ape_terminal_create(link, NULL);
	assert(terminal && !ape_terminal_bind(terminal, memory, size));
	assert(!ape_terminal_open_frontend(terminal));
	client = open(link, O_RDWR | O_NOCTTY);
	assert(client >= 0 && !ioctl(client, TIOCEXCL));
	close(client);
	watch.fd = ape_terminal_watch_fd(terminal);
	watch.events = POLLIN;
	assert(poll(&watch, 1, 2000) == 1 && (watch.revents & POLLIN));
	assert(!ape_terminal_handle_watch(terminal, watch.revents));
	client = open(link, O_RDWR | O_NOCTTY);
	assert(client >= 0 && ape_terminal_frontend_open(terminal));
	{
		struct pollfd master = { .fd = ape_terminal_master_fd(terminal), .events = POLLIN };
		struct ape_linux_console_shared *shared =
			(void *)((uint8_t *)memory + APE_LINUX_CONSOLE_OFFSET);
		uint32_t kicks = 0;
		char byte;

		shared->tx_producer = APE_LINUX_CONSOLE_RING_SIZE;

		assert(write(client, "old", 3) == 3 && poll(&master, 1, 2000) == 1);
		assert(!ape_terminal_handle_master(terminal, POLLIN, &kicks) && !kicks);
		assert(!ape_terminal_discard_input(terminal));
		assert(poll(&master, 1, 0) == 0);
		shared->tx_producer = 0;
		assert(write(client, "n", 1) == 1 && poll(&master, 1, 2000) == 1);
		assert(read(master.fd, &byte, 1) == 1 && byte == 'n');
	}
	close(client);
	ape_terminal_destroy(terminal);
	assert(!rmdir(directory));
}

static void check_raw_capture(void *memory, size_t size,
			      struct ape_linux_console_shared *shared)
{
	char path[] = "/tmp/tuxonape-console-test-XXXXXX";
	char backup[sizeof(path) + 2];
	uint8_t expected[APE_LINUX_CONSOLE_RING_SIZE];
	uint8_t actual[APE_LINUX_CONSOLE_RING_SIZE];
	struct ape_terminal *terminal;
	uint32_t kicks = 0;
	uint32_t flags = shared->flags;
	int fd = mkstemp(path);
	size_t i;

	assert(fd >= 0);
	terminal = ape_terminal_create(NULL, path);
	assert(terminal && !ape_terminal_bind(terminal, memory, size));
	ape_terminal_limit_log(terminal, path, sizeof(expected));
	for (i = 0; i < sizeof(expected); i++)
		expected[i] = (uint8_t)i;
	memcpy((uint8_t *)shared + shared->rx_offset, expected, sizeof(expected));
	shared->rx_producer = sizeof(expected);
	shared->flags &= ~APE_LINUX_CONSOLE_FLAG_IRQ_READY;
	assert(ape_terminal_capture(terminal, &kicks) == 1 && !kicks);
	assert(ape_terminal_capture(terminal, &kicks) == 0 && !kicks);
	assert(read(fd, actual, sizeof(actual)) == (ssize_t)sizeof(actual));
	assert(!memcmp(expected, actual, sizeof(actual)));
	assert(read(fd, actual, 1) == 0);
	shared->rx_producer += sizeof(expected);
	assert(ape_terminal_capture(terminal, &kicks) == 1 && !kicks);
	snprintf(backup, sizeof(backup), "%s.1", path);
	assert(!access(backup, R_OK));
	assert(!close(fd));
	fd = open(path, O_RDONLY);
	assert(fd >= 0);
	assert(read(fd, actual, sizeof(actual)) == (ssize_t)sizeof(actual));
	assert(!memcmp(expected, actual, sizeof(actual)));
	assert(read(fd, actual, 1) == 0);
	ape_terminal_destroy(terminal);
	close(fd);
	assert(!unlink(backup));
	assert(!unlink(path));
	shared->rx_producer = shared->rx_consumer = 0;
	shared->flags = flags;
}

static void check_log_destination(void)
{
	char directory[] = "/tmp/ape-log-test.XXXXXX";
	char original[sizeof(directory) + 16];
	char alias[sizeof(directory) + 16];
	struct stat info;
	int fd;

	assert(mkdtemp(directory));
	snprintf(original, sizeof(original), "%s/original", directory);
	snprintf(alias, sizeof(alias), "%s/alias", directory);
	fd = open(original, O_WRONLY | O_CREAT | O_EXCL, 0600);
	assert(fd >= 0 && write(fd, "keep", 4) == 4 && !close(fd));
	assert(!symlink(original, alias));
	assert(!ape_terminal_create(NULL, alias));
	assert(!unlink(alias) && !link(original, alias));
	assert(!ape_terminal_create(NULL, alias));
	assert(!unlink(alias) && !mkfifo(alias, 0600));
	assert(!ape_terminal_create(NULL, alias));
	assert(!stat(original, &info) && info.st_size == 4);
	assert(!unlink(alias) && !unlink(original) && !rmdir(directory));
}

int main(void)
{
	const size_t allocation_size = APE_LINUX_CONSOLE_OFFSET + 8192;
	struct ape_linux_console_shared *shared;
	struct ape_console_host console = { 0 };
	uint8_t input[APE_LINUX_CONSOLE_RING_SIZE];
	uint8_t output[APE_LINUX_CONSOLE_RING_SIZE];
	uint8_t *memory;
	size_t available;
	size_t i;

	memory = calloc(1, allocation_size);
	if (!memory)
		return fail("allocation failed");
	shared = (void *)(memory + APE_LINUX_CONSOLE_OFFSET);
	shared->version = APE_LINUX_CONSOLE_VERSION;
	shared->header_size = sizeof(*shared);
	shared->flags = APE_LINUX_CONSOLE_FLAG_READY |
		APE_LINUX_CONSOLE_FLAG_IRQ_READY;
	shared->tx_offset = APE_LINUX_CONSOLE_TX_OFFSET;
	shared->tx_size = APE_LINUX_CONSOLE_RING_SIZE;
	shared->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
	shared->rx_size = APE_LINUX_CONSOLE_RING_SIZE;
	shared->magic = APE_LINUX_CONSOLE_MAGIC;
	check_reattachment(memory, allocation_size);
	check_log_destination();
	check_raw_capture(memory, allocation_size, shared);

	shared->version++;
	if (ape_console_host_attach(&console, memory, allocation_size) != -1 ||
	    errno != EPROTO)
		return fail("incompatible console version was not rejected");
	shared->version--;
	{
		struct ape_linux_boot_desc *desc = (void *)(memory + APE_LINUX_BOOT_DESC_OFFSET);
		struct ape_linux_crash_record *crash = (void *)(memory + APE_LINUX_CRASH_OFFSET);
		struct ape_linux_console_shared previous = *shared;

		desc->magic = APE_LINUX_BOOT_MAGIC;
		desc->version = APE_LINUX_BOOT_VERSION;
		desc->header_size = sizeof(*desc);
		desc->state = APE_LINUX_BOOT_READY;
		desc->error = APE_LINUX_BOOT_ERROR_NONE;
		crash->magic = 0;
		crash->version = APE_LINUX_CRASH_VERSION;
		crash->exception = APE_LINUX_EXCEPTION_UNDEFINED;
		assert(!ape_monitor_exception_valid(crash));
		assert(!ape_monitor_boot_rejected(desc));

		crash->magic = APE_LINUX_CRASH_MAGIC;
		assert(ape_monitor_exception_valid(crash));
		assert(!ape_monitor_boot_rejected(desc));
		crash->version++;
		assert(!ape_monitor_exception_valid(crash));
		crash->version--;
		crash->exception = 0;
		assert(!ape_monitor_exception_valid(crash));
		crash->exception = APE_LINUX_EXCEPTION_UNDEFINED;
		crash->magic = 0;
		desc->error = APE_LINUX_BOOT_ERROR_HEADER;
		assert(!ape_monitor_boot_rejected(desc));
		desc->state = APE_LINUX_BOOT_ERROR;
		assert(!ape_monitor_exception_valid(crash));
		assert(ape_monitor_boot_rejected(desc));
		desc->error = APE_LINUX_BOOT_ERROR_DTB + 1;
		assert(!ape_monitor_boot_rejected(desc));
		desc->error = APE_LINUX_BOOT_ERROR_HEADER;
		desc->version++;
		assert(!ape_monitor_boot_rejected(desc));
		desc->version--;
		desc->header_size--;
		assert(!ape_monitor_boot_rejected(desc));
		desc->header_size++;
		crash->magic = APE_LINUX_CRASH_MAGIC;
		ape_monitor_invalidate(memory, allocation_size);
		assert(!ape_monitor_exception_valid(crash) && !ape_monitor_boot_rejected(desc));
		assert(ape_console_host_attach(&console, memory, allocation_size) == -1 &&
		       errno == ENODATA);
		shared->magic = APE_LINUX_CONSOLE_MAGIC;
		shared->version = 0;
		assert(ape_console_host_attach(&console, memory, allocation_size) == -1 &&
		       errno == ENODATA);
		*shared = previous;
		assert(!ape_console_host_attach(&console, memory, allocation_size));
	}

	shared->flags &= ~APE_LINUX_CONSOLE_FLAG_READY;
	if (ape_console_host_attach(&console, memory, allocation_size) != -1 ||
	    errno != ENODATA)
		return fail("console without READY was accepted");
	shared->flags |= APE_LINUX_CONSOLE_FLAG_READY;
	shared->rx_offset = 0x1000U;
	if (ape_console_host_attach(&console, memory, allocation_size) != -1 ||
	    errno != EPROTO)
		return fail("noncanonical RX ring was accepted");
	shared->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
	if (ape_console_host_attach(&console, memory,
				    APE_LINUX_CONSOLE_OFFSET + sizeof(*shared)) != -1 ||
	    errno != EINVAL)
		return fail("truncated console region was accepted");
	if (ape_console_host_attach(&console, memory, allocation_size))
		return fail("valid channel was rejected");
	if (!ape_console_host_irq_ready(&console))
		return fail("interrupt-ready flag was not visible");
	for (i = 0; i < sizeof(input); i++)
		input[i] = (uint8_t)(i * 17U);
	shared->tx_offset = 0x1000U;
	shared->tx_size = 0;
	if (ape_console_host_write(&console, input, sizeof(input)) !=
	    (ssize_t)sizeof(input) ||
	    ape_console_host_tx_available(&console, &available) || available ||
	    memcmp(memory + APE_LINUX_CONSOLE_OFFSET + APE_LINUX_CONSOLE_TX_OFFSET,
		   input, sizeof(input)))
		return fail("TX full-ring handling failed");
	shared->tx_consumer = sizeof(input);
	if (ape_console_host_tx_available(&console, &available) ||
	    available != sizeof(input))
		return fail("TX space publication was not observed");

	memcpy(memory + APE_LINUX_CONSOLE_OFFSET + APE_LINUX_CONSOLE_RX_OFFSET,
	       input, sizeof(input));
	shared->rx_offset = 0x1000U;
	shared->rx_size = 0;
	shared->rx_producer = sizeof(input);
	if (ape_console_host_read(&console, output, sizeof(output)) !=
	    (ssize_t)sizeof(output) || memcmp(input, output, sizeof(input)))
		return fail("RX full-ring handling failed");
	shared->rx_producer = shared->rx_consumer + APE_LINUX_CONSOLE_RING_SIZE + 1;
	if (ape_console_host_read(&console, output, sizeof(output)) != -1 ||
	    errno != EPROTO)
		return fail("malformed RX counters were accepted");

	shared->magic = APE_LINUX_CONSOLE_MAGIC ^ 1U;
	if (ape_console_host_attach(&console, memory, allocation_size) != -1 ||
	    errno != EPROTO || ape_console_host_irq_ready(&console))
		return fail("invalid channel header was accepted");
	free(memory);
	puts("ape-console-selftest: passed");
	return EXIT_SUCCESS;
}
