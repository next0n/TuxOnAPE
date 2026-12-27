// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <fcntl.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>

#include "ape_device.h"
#include "ape_console_host.h"
#include <ape_linux.h>

#define APE_DEVICE_PATH "/dev/ape-linux"

enum ape_device_reset_state {
	APE_DEVICE_RESET_CONFIRMED,
	APE_DEVICE_RUNNING,
	APE_DEVICE_RESET_UNCERTAIN,
};

struct ape_device {
	struct ape_linux_alloc_ram allocation;
	void *mapping;
	int fd;
	int event_fd;
	bool allocated;
	enum ape_device_reset_state reset_state;
	uint32_t pending_kicks;
	uint64_t boots;
	uint64_t resets;
	uint64_t doorbell_requests;
	uint64_t doorbell_coalesced;
	uint64_t event_snapshots;
	uint64_t mailbox_events;
};

struct ape_device *ape_device_open(void)
{
	struct ape_device *device;

	device = calloc(1, sizeof(*device));
	if (!device)
		return NULL;
	device->fd = open(APE_DEVICE_PATH, O_RDWR | O_CLOEXEC);
	device->event_fd = -1;
	device->mapping = MAP_FAILED;
	if (device->fd < 0) {
		free(device);
		return NULL;
	}
	return device;
}

int ape_device_get_info(struct ape_device *device,
			struct ape_linux_info *info)
{
	if (!device || !info) {
		errno = EINVAL;
		return -1;
	}
	memset(info, 0, sizeof(*info));
	return ioctl(device->fd, APE_LINUX_IOC_GET_INFO, info);
}

int ape_device_allocate(struct ape_device *device, uint64_t size)
{
	if (!device || !size || device->allocated ||
	    device->reset_state != APE_DEVICE_RESET_CONFIRMED) {
		errno = EINVAL;
		return -1;
	}
	device->allocation.size = size;
	if (ioctl(device->fd, APE_LINUX_IOC_ALLOC_RAM,
		  &device->allocation) < 0) {
		device->allocation.size = 0;
		return -1;
	}
	device->allocated = true;
	device->mapping = mmap(NULL, device->allocation.size,
		PROT_READ | PROT_WRITE, MAP_SHARED,
		device->allocation.dmabuf_fd, 0);
	if (device->mapping == MAP_FAILED) {
		int saved_errno = errno;

		/* Keep ownership and the export if the controller cannot roll back. */
		if (!ioctl(device->fd, APE_LINUX_IOC_FREE_RAM)) {
			close(device->allocation.dmabuf_fd);
			memset(&device->allocation, 0, sizeof(device->allocation));
			device->allocated = false;
		} else {
			device->reset_state = APE_DEVICE_RESET_UNCERTAIN;
		}
		errno = saved_errno;
		return -1;
	}
	return 0;
}

int ape_device_enable_events(struct ape_device *device, uint32_t events)
{
	struct ape_linux_eventfd request = { 0 };

	if (!device || device->event_fd >= 0) {
		errno = EINVAL;
		return -1;
	}
	device->event_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	if (device->event_fd < 0)
		return -1;
	request.eventfd = device->event_fd;
	request.events = events;
	if (ioctl(device->fd, APE_LINUX_IOC_SET_EVENTFD, &request) < 0) {
		int saved_errno = errno;

		close(device->event_fd);
		device->event_fd = -1;
		errno = saved_errno;
		return -1;
	}
	return 0;
}

int ape_device_boot(struct ape_device *device, uint64_t entry_iova,
		    uint64_t timer_rate_hz)
{
	struct ape_linux_boot boot = {
		.entry_iova = entry_iova,
		.timer_rate_hz = timer_rate_hz,
		.flags = APE_LINUX_BOOT_USE_VECTOR_TABLE,
	};

	if (!device || device->mapping == MAP_FAILED ||
	    device->reset_state != APE_DEVICE_RESET_CONFIRMED) {
		errno = EINVAL;
		return -1;
	}
	if (ioctl(device->fd, APE_LINUX_IOC_BOOT, &boot) < 0) {
		device->reset_state = APE_DEVICE_RESET_UNCERTAIN;
		return -1;
	}
	device->reset_state = APE_DEVICE_RUNNING;
	device->boots++;
	return 0;
}

int ape_device_stop(struct ape_device *device)
{
	if (!device) {
		errno = EINVAL;
		return -1;
	}
	if (device->reset_state == APE_DEVICE_RESET_CONFIRMED)
		return 0;
	if (ioctl(device->fd, APE_LINUX_IOC_STOP) < 0) {
		device->reset_state = APE_DEVICE_RESET_UNCERTAIN;
		return -1;
	}
	device->reset_state = APE_DEVICE_RESET_CONFIRMED;
	device->pending_kicks = 0;
	device->resets++;
	return 0;
}

int ape_device_flush_kicks(struct ape_device *device)
{
	struct ape_linux_kick request = { 0 };

	if (!device) {
		errno = EINVAL;
		return -1;
	}
	if (!device->pending_kicks)
		return 0;
	request.events = device->pending_kicks;
	if (!ioctl(device->fd, APE_LINUX_IOC_KICK, &request)) {
		device->pending_kicks = 0;
		return 0;
	}
	if (errno == EBUSY)
		return 1;
	return -1;
}

int ape_device_kick(struct ape_device *device, uint32_t events)
{
	int result;

	if (!device || !events || (events & ~APE_LINUX_MBOX_HOST_EVENTS)) {
		errno = EINVAL;
		return -1;
	}
	device->doorbell_requests++;
	/* One occupied mailbox may name different channels. Retain all bits. */
	device->pending_kicks |= events;
	result = ape_device_flush_kicks(device);
	if (result > 0)
		device->doorbell_coalesced++;
	return result < 0 ? -1 : 0;
}

int ape_device_take_event(struct ape_device *device,
			  struct ape_linux_event *event)
{
	uint64_t count;
	ssize_t result;

	if (!device || device->event_fd < 0 || !event) {
		errno = EINVAL;
		return -1;
	}
	result = read(device->event_fd, &count, sizeof(count));
	if (result < 0 && errno != EAGAIN)
		return -1;
	if (result >= 0 && result != sizeof(count)) {
		errno = EIO;
		return -1;
	}
	memset(event, 0, sizeof(*event));
	if (ioctl(device->fd, APE_LINUX_IOC_GET_EVENT, event) < 0)
		return -1;
	device->event_snapshots++;
	if (event->events & APE_LINUX_EVENT_MAILBOX_RX)
		device->mailbox_events++;
	return 0;
}

static int64_t event_time_ms(void)
{
	struct timespec now;

	if (clock_gettime(CLOCK_MONOTONIC, &now) < 0)
		return -1;
	return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

bool ape_device_monitor_failed(const struct ape_device *device)
{
	const void *mapping = device->mapping;
	const volatile struct ape_linux_boot_desc *boot;
	const volatile struct ape_linux_crash_record *crash;
	uint64_t size = device->allocation.size;

	if (mapping == MAP_FAILED)
		return false;
	boot = mapping + APE_LINUX_BOOT_DESC_OFFSET;
	crash = mapping + APE_LINUX_CRASH_OFFSET;
	return (size >= APE_LINUX_CRASH_OFFSET + sizeof(*crash) &&
		ape_monitor_exception_valid(crash)) ||
	       (size >= APE_LINUX_BOOT_DESC_OFFSET + sizeof(*boot) &&
		ape_monitor_boot_rejected(boot));
}

int ape_device_wait_monitor(struct ape_device *device, int timeout_ms)
{
	struct ape_linux_event event;
	struct ape_console_host console;
	struct pollfd descriptor;
	int64_t now, deadline;
	int result;

	if (!device || device->event_fd < 0 || timeout_ms <= 0 ||
	    device->mapping == MAP_FAILED) {
		errno = EINVAL;
		return -1;
	}
	now = event_time_ms();
	if (now < 0)
		return -1;
	deadline = now + timeout_ms;
	descriptor.fd = device->event_fd;
	descriptor.events = POLLIN;
	for (;;) {
		if (ape_device_take_event(device, &event))
			return -1;
		result = ape_console_host_attach(&console, device->mapping,
						device->allocation.size);
		if ((event.events & APE_LINUX_EVENT_MONITOR_CRASH) ||
		    ape_device_monitor_failed(device)) {
			errno = EPROTO;
			return -1;
		}
		if (!result)
			return 0;
		if (errno != ENODATA)
			return -1;
		now = event_time_ms();
		if (now < 0)
			return -1;
		if (now >= deadline)
			break;
		/* An overwritten hint cannot hide a retained READY publication. */
		result = poll(&descriptor, 1, deadline - now < 20 ? deadline - now : 20);
		if (result < 0 && errno != EINTR)
			return -1;
		if (result > 0 && !(descriptor.revents & POLLIN)) {
			errno = EIO;
			return -1;
		}
	}
	errno = ETIMEDOUT;
	return -1;
}

int ape_device_drain_events(struct ape_device *device)
{
	uint64_t count;
	ssize_t result;

	if (!device || device->event_fd < 0) {
		errno = EINVAL;
		return -1;
	}
	for (;;) {
		result = read(device->event_fd, &count, sizeof(count));
		if (result == sizeof(count))
			continue;
		if (result < 0 && errno == EINTR)
			continue;
		if (result < 0 && errno == EAGAIN)
			return 0;
		errno = result < 0 ? errno : EIO;
		return -1;
	}
}

void *ape_device_mapping(const struct ape_device *device)
{
	return device ? device->mapping : MAP_FAILED;
}

uint64_t ape_device_size(const struct ape_device *device)
{
	return device ? device->allocation.size : 0;
}

uint64_t ape_device_iova(const struct ape_device *device)
{
	return device ? device->allocation.iova_base : 0;
}

int ape_device_event_fd(const struct ape_device *device)
{
	return device ? device->event_fd : -1;
}

bool ape_device_running(const struct ape_device *device)
{
	return device && device->reset_state == APE_DEVICE_RUNNING;
}

bool ape_device_reset_confirmed(const struct ape_device *device)
{
	return device && device->reset_state == APE_DEVICE_RESET_CONFIRMED;
}

void ape_device_get_activity(const struct ape_device *device,
			     struct ape_device_activity *activity)
{
	if (!activity)
		return;
	memset(activity, 0, sizeof(*activity));
	if (!device)
		return;
	activity->boots = device->boots;
	activity->resets = device->resets;
	activity->doorbell_requests = device->doorbell_requests;
	activity->doorbell_coalesced = device->doorbell_coalesced;
	activity->event_snapshots = device->event_snapshots;
	activity->mailbox_events = device->mailbox_events;
}

int ape_device_close(struct ape_device *device)
{
	struct ape_linux_eventfd eventfd_request = {
		.eventfd = -1,
	};
	int saved_errno = 0;

	if (!device)
		return 0;
	if (ape_device_stop(device) && !saved_errno)
		saved_errno = errno;
	if (device->event_fd >= 0) {
		if (ioctl(device->fd, APE_LINUX_IOC_SET_EVENTFD,
			  &eventfd_request) < 0 && !saved_errno)
			saved_errno = errno;
		if (close(device->event_fd) && !saved_errno)
			saved_errno = errno;
	}
	if (device->mapping != MAP_FAILED &&
	    munmap(device->mapping, device->allocation.size) && !saved_errno)
		saved_errno = errno;
	if (device->allocated &&
	    close(device->allocation.dmabuf_fd) && !saved_errno)
		saved_errno = errno;
	if (device->allocated &&
	    ioctl(device->fd, APE_LINUX_IOC_FREE_RAM) < 0 && !saved_errno)
		saved_errno = errno;
	if (close(device->fd) && !saved_errno)
		saved_errno = errno;
	free(device);
	if (!saved_errno)
		return 0;
	errno = saved_errno;
	return -1;
}
