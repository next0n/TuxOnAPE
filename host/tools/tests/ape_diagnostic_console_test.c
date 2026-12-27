// SPDX-License-Identifier: BSD-3-Clause
#define _GNU_SOURCE
#include <assert.h>
#include <stdbool.h>
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdio.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/wait.h>
#include <unistd.h>

#include "ape_diagnostics.h"
#include "ape_linux.h"

static struct ape_linux_console_shared *ring;
static void *backing;
static size_t backing_size;
static int notification;
static unsigned int kicks;
static unsigned int stop_requests;
static bool stopped;
static bool omit_wakeup;
static bool omit_boot_hint;
static bool fail_boot;
static bool released;
static bool allocation_only;
static bool fail_allocation_release;
static bool run_stress;
static unsigned int loopback_rounds;
static enum reset_fault {
	RESET_OK,
	STOP_FAILS_FREE_RECOVERS,
	RESET_UNCONFIRMED,
} reset_fault;
static bool cancel_under_pressure;
static pid_t consumer;

static bool continuous_output;
static size_t captured;

ssize_t __real_write(int fd, const void *buffer, size_t count);

ssize_t __wrap_write(int fd, const void *buffer, size_t count)
{
	assert(fd != STDOUT_FILENO || !stop_requests);
	if (!continuous_output || fd != STDOUT_FILENO)
		return __real_write(fd, buffer, count);

	captured += count;
	/* Keep the producer ahead until input dispatch handles the escape. */
	assert(captured <= 2 * APE_LINUX_CONSOLE_RING_SIZE);
	ring->rx_producer += count;
	return count;
}

int __wrap_open(const char *path, int flags, ...)
{
	if (!strcmp(path, "monitor")) {
		int fd = memfd_create("monitor-image", MFD_CLOEXEC);

		assert(fd >= 0 && !ftruncate(fd, 32));
		return fd;
	}
	assert(!strcmp(path, "/dev/ape-linux"));
	return openat(AT_FDCWD, "/dev/null", flags);
}

int __wrap_ioctl(int fd, unsigned long request, ...)
{
	struct ape_linux_alloc_ram *allocation;
	va_list args;
	int result = 0;

	(void)fd;
	va_start(args, request);
	switch (request) {
	case APE_LINUX_IOC_ALLOC_RAM:
		allocation = va_arg(args, struct ape_linux_alloc_ram *);
		allocation->dmabuf_fd = memfd_create("monitor", MFD_CLOEXEC);
		assert(allocation->dmabuf_fd >= 0);
		assert(!ftruncate(allocation->dmabuf_fd, allocation->size));
		backing_size = allocation->size;
		backing = mmap(NULL, backing_size, PROT_READ | PROT_WRITE,
			       MAP_SHARED, allocation->dmabuf_fd, 0);
		assert(backing != MAP_FAILED);
		ring = backing + APE_LINUX_CONSOLE_OFFSET;
		break;
	case APE_LINUX_IOC_SET_EVENTFD:
		notification = va_arg(args, struct ape_linux_eventfd *)->eventfd;
		break;
	case APE_LINUX_IOC_BOOT:
		if (fail_boot) {
			errno = EIO;
			result = -1;
			break;
		}
		ring->magic = APE_LINUX_CONSOLE_MAGIC;
		ring->version = APE_LINUX_CONSOLE_VERSION;
		ring->header_size = sizeof(*ring);
		ring->flags = APE_LINUX_CONSOLE_FLAG_READY;
		ring->tx_offset = APE_LINUX_CONSOLE_TX_OFFSET;
		ring->rx_offset = APE_LINUX_CONSOLE_RX_OFFSET;
		ring->tx_size = ring->rx_size = APE_LINUX_CONSOLE_RING_SIZE;
		if (run_stress) {
			static const char banner[] = "APE monitor ready\r\n";

			*(uint32_t *)(backing + 0x0f00) = 0x41504521U;
			memcpy((char *)ring + ring->rx_offset, banner, sizeof(banner) - 1);
			ring->rx_producer = sizeof(banner) - 1;
		} else {
			/* Leave one byte free to force a partial write. */
			ring->tx_producer = ring->tx_size - 1;
		}
		if (continuous_output)
			ring->rx_producer = ring->rx_size;
		if (!omit_boot_hint)
			assert(!eventfd_write(notification, 1));
		break;
	case APE_LINUX_IOC_GET_EVENT: {
		struct ape_linux_event *event = va_arg(args, struct ape_linux_event *);

		if ((uintptr_t)event == 1) {
			assert(run_stress && !loopback_rounds);
			assert(!eventfd_write(notification, 1));
			errno = EFAULT;
			result = -1;
		} else if (run_stress) {
			event->events = APE_LINUX_EVENT_CONSOLE_RX;
			if (!loopback_rounds)
				event->events |= APE_LINUX_EVENT_MONITOR_READY;
		} else {
			event->events = kicks ? APE_LINUX_EVENT_CONSOLE_TX_SPACE :
				(omit_boot_hint ? 0 : APE_LINUX_EVENT_MONITOR_READY);
		}
		break;
	}
	case APE_LINUX_IOC_KICK_TX: {
		uint8_t *tx = (void *)ring + ring->tx_offset;
		uint8_t *rx = (void *)ring + ring->rx_offset;
		uint32_t count = ring->tx_producer - ring->tx_consumer;

		assert(run_stress && count == ring->tx_size && !stop_requests);
		for (uint32_t i = 0; i < count; i++)
			rx[(ring->rx_producer + i) % ring->rx_size] =
				tx[(ring->tx_consumer + i) % ring->tx_size];
		ring->tx_consumer += count;
		ring->rx_producer += count;
		loopback_rounds++;
		assert(!eventfd_write(notification, 1));
		break;
	}
	case APE_LINUX_IOC_KICK:
		assert(!stop_requests);
		assert(va_arg(args, struct ape_linux_kick *)->events == APE_LINUX_MBOX_CONSOLE_RX);
		/* Model consumption on an already pending console wakeup. */
		if ((omit_wakeup || cancel_under_pressure) && !kicks) {
			consumer = fork();
			assert(consumer >= 0);
			if (!consumer) {
				usleep(35000);
				if (cancel_under_pressure)
					assert(!kill(getppid(), SIGTERM));
				else
					__atomic_store_n(&ring->tx_consumer, ring->tx_producer,
							 __ATOMIC_RELEASE);
				_exit(0);
			}
		} else {
			ring->tx_consumer = ring->tx_producer;
			if (!omit_wakeup)
				assert(!eventfd_write(notification, 1));
		}
		if (!kicks++) {
			errno = EBUSY;
			result = -1;
		}
		break;
	case APE_LINUX_IOC_STOP:
		stop_requests++;
		if (reset_fault != RESET_OK) {
			errno = EIO;
			result = -1;
		} else {
			stopped = true;
		}
		break;
	case APE_LINUX_IOC_FREE_RAM:
		assert(notification == -1);
		if (allocation_only) {
			/* The exclusive open was quiescent and this command never boots. */
			assert(!stop_requests);
			if (fail_allocation_release) {
				errno = EIO;
				result = -1;
			} else {
				released = true;
			}
		} else if (reset_fault == RESET_UNCONFIRMED) {
			assert(!stopped);
			errno = EIO;
			result = -1;
		} else {
			/* FREE_RAM asserts reset itself if the earlier STOP failed. */
			assert(stopped || reset_fault == STOP_FAILS_FREE_RECOVERS);
			stopped = released = true;
		}
		break;
	default:
		assert(0);
	}
	va_end(args);
	return result;
}

static void check_teardown(void)
{
	assert(stop_requests == 1);
	assert(stopped == (reset_fault != RESET_UNCONFIRMED));
	assert(released == stopped);
	assert(!munmap(backing, backing_size));
}

static void exercise(const char *input, unsigned int expected_kicks)
{
	int pipefd[2];
	unsigned char *tx;

	stop_requests = kicks = 0;
	stopped = released = false;
	assert(!pipe(pipefd));
	assert(write(pipefd[1], input, strlen(input)) == (ssize_t)strlen(input));
	close(pipefd[1]);
	assert(dup2(pipefd[0], STDIN_FILENO) == STDIN_FILENO);
	close(pipefd[0]);
	assert(ape_diagnostics_console("monitor", 8192, NULL) ==
	       (fail_boot || reset_fault != RESET_OK ? 1 : 0));
	if (omit_wakeup || cancel_under_pressure) {
		assert(waitpid(consumer, NULL, 0) == consumer);
		assert(kicks >= expected_kicks);
	} else {
		assert(kicks == expected_kicks);
	}
	tx = (unsigned char *)ring + ring->tx_offset;
	if (cancel_under_pressure) {
		assert(kicks == 1 && tx[ring->tx_size - 1] == 'A' && tx[0] != 'B');
	} else if (expected_kicks) {
		assert(tx[ring->tx_size - 1] == 'A' && tx[0] == 'B');
		assert(ring->tx_consumer == ring->tx_size + 1);
	}
	check_teardown();
}

int main(void)
{
	alarm(5);
	exercise("AB", 2);
	exercise("\035ignored", 0);
	omit_boot_hint = omit_wakeup = true;
	exercise("AB", 2);
	omit_boot_hint = omit_wakeup = false;
	cancel_under_pressure = true;
	exercise("AB", 1);
	cancel_under_pressure = false;
	continuous_output = true;
	exercise("\035", 0);
	assert(captured >= APE_LINUX_CONSOLE_RING_SIZE);
	continuous_output = false;
	fail_boot = true;
	exercise("", 0);
	fail_boot = false;
	for (reset_fault = RESET_OK; reset_fault <= RESET_UNCONFIRMED; reset_fault++) {
		exercise("\035", 0);
		stop_requests = loopback_rounds = 0;
		stopped = released = false;
		run_stress = true;
		assert(ape_diagnostics_run_monitor("monitor", 8192) ==
		       (reset_fault == RESET_OK ? 0 : 1));
		assert(loopback_rounds == 8);
		check_teardown();
		run_stress = false;
	}
	allocation_only = true;
	for (int failure = 0; failure <= 1; failure++) {
		stop_requests = 0;
		notification = -1;
		fail_allocation_release = failure;
		released = false;
		assert(ape_diagnostics_alloc(8192) == failure);
		assert(released == !failure);
		assert(!munmap(backing, backing_size));
	}
	puts("Diagnostic console, monitor loopback, and reset recovery: passed");
	return 0;
}
