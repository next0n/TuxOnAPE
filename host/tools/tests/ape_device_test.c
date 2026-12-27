// SPDX-License-Identifier: BSD-3-Clause

#include <assert.h>
#include <errno.h>
#include <fcntl.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/wait.h>
#include <unistd.h>

#include "ape_device.h"
#include <ape_linux.h>

static int kick_error;
static unsigned int kick_calls;
static uint32_t last_events;
static int notification_fd;
static uint32_t pending_events;
static int boot_error, stop_error, free_error;
static unsigned int stop_calls, free_calls;
static int allocation_fd = -1;
static int export_fd;

int __real_open(const char *path, int flags, ...);

int __wrap_open(const char *path, int flags, ...)
{
	assert(!strcmp(path, "/dev/ape-linux"));
	return __real_open("/dev/null", flags);
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
	va_list args;
	struct ape_linux_kick *kick;

	(void)fd;
	if (request == APE_LINUX_IOC_BOOT) {
		errno = boot_error;
		return boot_error ? -1 : 0;
	}
	if (request == APE_LINUX_IOC_STOP) {
		stop_calls++;
		errno = stop_error;
		return stop_error ? -1 : 0;
	}
	if (request == APE_LINUX_IOC_FREE_RAM) {
		free_calls++;
		errno = free_error;
		return free_error ? -1 : 0;
	}
	va_start(args, request);
	if (request == APE_LINUX_IOC_ALLOC_RAM) {
		struct ape_linux_alloc_ram *alloc = va_arg(args, struct ape_linux_alloc_ram *);

		alloc->dmabuf_fd = dup(allocation_fd < 0 ? fd : allocation_fd);
		assert(alloc->dmabuf_fd >= 0);
		export_fd = alloc->dmabuf_fd;
		va_end(args);
		return 0;
	}
	if (request == APE_LINUX_IOC_SET_EVENTFD) {
		notification_fd = va_arg(args, struct ape_linux_eventfd *)->eventfd;
		va_end(args);
		return 0;
	}
	if (request == APE_LINUX_IOC_GET_EVENT) {
		va_arg(args, struct ape_linux_event *)->events = pending_events;
		va_end(args);
		pending_events = 0;
		return 0;
	}
	assert(request == APE_LINUX_IOC_KICK);
	kick = va_arg(args, struct ape_linux_kick *);
	last_events = kick->events;
	va_end(args);
	kick_calls++;
	if (!kick_error)
		return 0;
	errno = kick_error;
	return -1;
}

static void check_reset_and_allocation_failure(int backing_fd)
{
	struct ape_device *device = ape_device_open();
	unsigned int calls;

	assert(device);
	/* Mapping /dev/null fails. The controller also rejects rollback. */
	free_error = EIO;
	assert(ape_device_allocate(device, 4096) == -1 && errno == ENODEV);
	assert(free_calls == 1 && fcntl(export_fd, F_GETFD) >= 0);
	assert(ape_device_allocate(device, 4096) == -1 && errno == EINVAL);
	assert(ape_device_boot(device, 0, 0) == -1 && errno == EINVAL);
	free_error = 0;
	assert(!ape_device_close(device));
	assert(free_calls == 2 && stop_calls == 1);
	assert(fcntl(export_fd, F_GETFD) == -1 && errno == EBADF);

	device = ape_device_open();
	assert(device);
	allocation_fd = backing_fd;
	assert(!ape_device_allocate(device, 4096));
	calls = stop_calls;
	boot_error = EIO;
	assert(ape_device_boot(device, 0, 0) == -1 && errno == EIO);
	assert(!ape_device_running(device));
	assert(ape_device_boot(device, 0, 0) == -1 && errno == EINVAL);
	stop_error = EIO;
	assert(ape_device_stop(device) == -1 && errno == EIO);
	stop_error = 0;
	assert(!ape_device_stop(device) && stop_calls == calls + 2);
	assert(!ape_device_stop(device) && stop_calls == calls + 2);
	boot_error = 0;
	assert(!ape_device_boot(device, 0, 0));
	assert(!ape_device_close(device) && stop_calls == calls + 3);
}

int main(void)
{
	struct ape_device *device = ape_device_open();
	struct ape_device_activity activity;
	struct ape_linux_console_shared *console;
	struct ape_linux_crash_record *crash;
	unsigned int calls;
	FILE *backing = tmpfile();
	pid_t publisher;
	int publisher_status;

	assert(device && backing);
	assert(!ftruncate(fileno(backing), 0x4000));
	check_reset_and_allocation_failure(fileno(backing));
	assert(!ape_device_allocate(device, 0x4000));
	assert(!ape_device_boot(device, 0, 0));
	assert(!ape_device_flush_kicks(device));
	assert(!kick_calls);

	/* A different channel occupies the mailbox; nothing was delivered. */
	kick_error = EBUSY;
	assert(!ape_device_kick(device, APE_LINUX_MBOX_CONTROL));
	assert(kick_calls == 1 && last_events == APE_LINUX_MBOX_CONTROL);
	assert(ape_device_flush_kicks(device) == 1);
	assert(!ape_device_kick(device, APE_LINUX_MBOX_SERVICES));
	assert(!ape_device_kick(device, APE_LINUX_MBOX_CONTROL));
	assert(last_events == (APE_LINUX_MBOX_CONTROL | APE_LINUX_MBOX_SERVICES));
	ape_device_get_activity(device, &activity);
	assert(activity.doorbell_requests == 3);
	assert(activity.doorbell_coalesced == 3);

	/* Delivery succeeds without a new request or guest eventfd wakeup. */
	kick_error = 0;
	assert(!ape_device_flush_kicks(device));
	assert(last_events == (APE_LINUX_MBOX_CONTROL | APE_LINUX_MBOX_SERVICES));
	calls = kick_calls;
	assert(!ape_device_flush_kicks(device) && kick_calls == calls);

	/* Hard errors propagate and invalid requests cannot poison the mask. */
	kick_error = EIO;
	assert(ape_device_kick(device, APE_LINUX_MBOX_SERVICES) == -1);
	assert(errno == EIO);
	calls = kick_calls;
	assert(ape_device_kick(device, 0) == -1 && errno == EINVAL);
	assert(ape_device_kick(device, ~APE_LINUX_MBOX_HOST_EVENTS) == -1);
	assert(errno == EINVAL && kick_calls == calls);
	kick_error = 0;
	assert(!ape_device_flush_kicks(device));
	assert(last_events == APE_LINUX_MBOX_SERVICES);

	/* A retained reset must not carry hints into a new generation. */
	kick_error = EBUSY;
	assert(!ape_device_kick(device, APE_LINUX_MBOX_CONTROL));
	assert(!ape_device_stop(device));
	calls = kick_calls;
	assert(!ape_device_flush_kicks(device) && kick_calls == calls);
	assert(!ape_device_boot(device, 0, 0));
	kick_error = 0;
	assert(!ape_device_kick(device, APE_LINUX_MBOX_SERVICES));
	assert(last_events == APE_LINUX_MBOX_SERVICES);
	assert(!ape_device_enable_events(device, APE_LINUX_EVENT_ALL));
	pending_events = APE_LINUX_EVENT_MONITOR_READY | APE_LINUX_EVENT_MONITOR_CRASH;
	assert(!eventfd_write(notification_fd, 1));
	assert(ape_device_wait_monitor(device, 200) == -1 && errno == EPROTO);
	pending_events = APE_LINUX_EVENT_MONITOR_READY;
	assert(ape_device_wait_monitor(device, 5) == -1 && errno == ETIMEDOUT);
	console = ape_device_mapping(device) + APE_LINUX_CONSOLE_OFFSET;
	console->magic = APE_LINUX_CONSOLE_MAGIC;
	console->version = APE_LINUX_CONSOLE_VERSION;
	console->header_size = sizeof(*console);
	console->tx_offset = APE_LINUX_CONSOLE_TX_OFFSET;
	console->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
	console->tx_size = APE_LINUX_CONSOLE_RING_SIZE;
	console->rx_size = APE_LINUX_CONSOLE_RING_SIZE;
	publisher = fork();
	assert(publisher >= 0);
	if (!publisher) {
		usleep(30000);
		__atomic_store_n(&console->flags, APE_LINUX_CONSOLE_FLAG_READY, __ATOMIC_RELEASE);
		_exit(0);
	}
	assert(!ape_device_wait_monitor(device, 200));
	assert(waitpid(publisher, &publisher_status, 0) == publisher);
	assert(WIFEXITED(publisher_status) && !WEXITSTATUS(publisher_status));
	crash = ape_device_mapping(device) + APE_LINUX_CRASH_OFFSET;
	assert(!ape_device_monitor_failed(device));
	crash->version = APE_LINUX_CRASH_VERSION;
	crash->exception = APE_LINUX_EXCEPTION_UNDEFINED;
	__atomic_store_n(&crash->magic, APE_LINUX_CRASH_MAGIC, __ATOMIC_RELEASE);
	assert(ape_device_monitor_failed(device));
	assert(ape_device_wait_monitor(device, 200) == -1 && errno == EPROTO);

	assert(!ape_device_close(device));
	assert(!fclose(backing));
	puts("APE device notification and monitor handshake self-test: passed");
	return 0;
}
