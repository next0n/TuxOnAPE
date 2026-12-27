// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <poll.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <termios.h>
#include <unistd.h>

#include "ape_log_file.h"
#include "ape_console_host.h"
#include "ape_device.h"
#include "ape_diagnostics.h"
#include "ape_linux.h"
#include "linux_image.h"

#define APE_DEVICE "/dev/ape-linux"

_Static_assert(sizeof(struct ape_linux_info) == 144,
	       "driver information size mismatch");
_Static_assert(sizeof(struct ape_linux_boot) == 48,
	       "boot request size mismatch");

static int open_ape(void);
static volatile sig_atomic_t console_stop;

int ape_diagnostics_alloc(uint64_t size)
{
	struct ape_linux_alloc_ram request;
	uint32_t *mapping;
	size_t words;
	int ape_fd;
	int ret = EXIT_FAILURE;

	if (size < sizeof(*mapping)) {
		fprintf(stderr, "invalid allocation size: %" PRIu64 "\n", size);
		return EXIT_FAILURE;
	}

	memset(&request, 0, sizeof(request));
	request.size = size;
	ape_fd = open_ape();
	if (ape_fd < 0)
		return EXIT_FAILURE;
	if (ioctl(ape_fd, APE_LINUX_IOC_ALLOC_RAM, &request) < 0) {
		fprintf(stderr, "ALLOC_RAM failed: %s\n", strerror(errno));
		goto out_ape;
	}

	mapping = mmap(NULL, request.size, PROT_READ | PROT_WRITE, MAP_SHARED,
		       request.dmabuf_fd, 0);
	if (mapping == MAP_FAILED) {
		fprintf(stderr, "DMA-buf mmap failed: %s\n", strerror(errno));
		goto out_dmabuf;
	}

	words = request.size / sizeof(*mapping);
	mapping[0] = 0x41504530U;
	mapping[words - 1] = 0x41504531U;
	if (mapping[0] != 0x41504530U || mapping[words - 1] != 0x41504531U) {
		fprintf(stderr, "DMA-buf readback failed\n");
		goto out_mapping;
	}

	printf("Allocated:   %" PRIu64 " bytes\n", (uint64_t)request.size);
	printf("A9 IOVA:     0x%08" PRIx64 "\n",
	       (uint64_t)request.iova_base);
	printf("DMA-buf fd:  %d\n", request.dmabuf_fd);
	printf("Readback:    passed\n");
	ret = EXIT_SUCCESS;

out_mapping:
	munmap(mapping, request.size);
out_dmabuf:
	close(request.dmabuf_fd);
	if (ioctl(ape_fd, APE_LINUX_IOC_FREE_RAM) < 0) {
		fprintf(stderr, "FREE_RAM failed: %s\n", strerror(errno));
		ret = EXIT_FAILURE;
	}
out_ape:
	close(ape_fd);
	return ret;
}

int ape_diagnostics_check_image(const char *monitor_path,
				const char *kernel_path, const char *dtb_path,
				const char *initrd_path,
				uint64_t selected_size)
{
	uint64_t required_size;

	if (ape_linux_image_required_size(monitor_path, kernel_path, dtb_path,
					  initrd_path, &required_size))
		return EXIT_FAILURE;
	if (selected_size < required_size || selected_size > 0x80000000ULL) {
		fprintf(stderr,
			"RAM size must fit the stock A9 aperture: selected %" PRIu64 ", minimum %" PRIu64
			" bytes\n", selected_size, required_size);
		return EXIT_FAILURE;
	}
	printf("Selected RAM: %" PRIu64 " bytes\n", selected_size);
	printf("Required RAM: %" PRIu64 " bytes\n", required_size);
	return EXIT_SUCCESS;
}

static int wait_event(int ape_fd, int event_fd, struct ape_linux_event *event,
		      uint64_t *event_count)
{
	struct pollfd pollfd = {
		.fd = event_fd,
		.events = POLLIN,
	};

	if (poll(&pollfd, 1, 2000) != 1 || !(pollfd.revents & POLLIN))
		return -1;
	if (read(event_fd, event_count, sizeof(*event_count)) !=
	    sizeof(*event_count))
		return -1;
	memset(event, 0, sizeof(*event));
	if (ioctl(ape_fd, APE_LINUX_IOC_GET_EVENT, event) < 0)
		return -1;
	return 0;
}

static int check_monitor_event(const struct ape_linux_event *event)
{
	if (!(event->events & APE_LINUX_EVENT_MONITOR_CRASH))
		return 0;
	fprintf(stderr, "monitor reported a failure\n");
	return -1;
}

static int test_event_retry(int ape_fd, int event_fd,
			    struct ape_linux_event *event,
			    uint64_t *event_count)
{
	struct pollfd pollfd = {
		.fd = event_fd,
		.events = POLLIN,
	};
	uint64_t retry_count;

	if (poll(&pollfd, 1, 2000) != 1 || !(pollfd.revents & POLLIN))
		return -1;
	if (read(event_fd, event_count, sizeof(*event_count)) !=
	    sizeof(*event_count))
		return -1;

	errno = 0;
	if (ioctl(ape_fd, APE_LINUX_IOC_GET_EVENT,
		  (void *)(uintptr_t)1) != -1 || errno != EFAULT) {
		fprintf(stderr,
			"GET_EVENT invalid-pointer test did not fail with EFAULT\n");
		return -1;
	}

	pollfd.fd = ape_fd;
	pollfd.events = POLLIN;
	pollfd.revents = 0;
	if (poll(&pollfd, 1, 0) != 1 || !(pollfd.revents & POLLIN)) {
		fprintf(stderr, "GET_EVENT retry was not visible through poll\n");
		return -1;
	}

	pollfd.fd = event_fd;
	pollfd.events = POLLIN;
	pollfd.revents = 0;
	if (poll(&pollfd, 1, 2000) != 1 || !(pollfd.revents & POLLIN) ||
	    read(event_fd, &retry_count, sizeof(retry_count)) !=
	    sizeof(retry_count)) {
		fprintf(stderr, "GET_EVENT retry did not re-notify eventfd\n");
		return -1;
	}
	*event_count += retry_count;

	memset(event, 0, sizeof(*event));
	if (ioctl(ape_fd, APE_LINUX_IOC_GET_EVENT, event) < 0) {
		fprintf(stderr, "GET_EVENT retry failed: %s\n", strerror(errno));
		return -1;
	}
	return 0;
}

int ape_diagnostics_run_monitor(const char *path, uint64_t size)
{
	const uint32_t expected = 0x41504521U;
	const size_t result_offset = 0x0f00;
	static const uint8_t banner[] = "APE monitor ready\r\n";
	const unsigned int loopback_rounds = 8;
	struct ape_linux_alloc_ram allocation;
	struct ape_linux_boot boot;
	struct ape_linux_event event;
	struct ape_linux_eventfd eventfd_request;
	struct ape_console_host console = { 0 };
	volatile uint32_t *result_word;
	uint8_t transmitted[APE_LINUX_CONSOLE_RING_SIZE];
	uint8_t received[APE_LINUX_CONSOLE_RING_SIZE];
	void *mapping = MAP_FAILED;
	size_t loaded;
	unsigned int attempt;
	unsigned int round;
	size_t i;
	uint64_t event_count;
	uint64_t total_events = 0;
	ssize_t count;
	int ape_fd;
	int event_fd = -1;
	int ret = EXIT_FAILURE;

	if (!size) {
		fprintf(stderr, "invalid allocation size\n");
		return EXIT_FAILURE;
	}

	memset(&allocation, 0, sizeof(allocation));
	allocation.size = size;
	ape_fd = open_ape();
	if (ape_fd < 0)
		return EXIT_FAILURE;
	if (ioctl(ape_fd, APE_LINUX_IOC_ALLOC_RAM, &allocation) < 0) {
		fprintf(stderr, "ALLOC_RAM failed: %s\n", strerror(errno));
		goto out_ape;
	}

	mapping = mmap(NULL, allocation.size, PROT_READ | PROT_WRITE,
		       MAP_SHARED, allocation.dmabuf_fd, 0);
	if (mapping == MAP_FAILED) {
		fprintf(stderr, "DMA-buf mmap failed: %s\n", strerror(errno));
		goto out_dmabuf;
	}
	ape_monitor_invalidate(mapping, allocation.size);
	if (ape_raw_image_load(path, mapping, allocation.size, &loaded))
		goto out_mapping;
	if (loaded > result_offset) {
		fprintf(stderr, "monitor image overlaps the direct diagnostic result word\n");
		goto out_mapping;
	}
	if (result_offset + sizeof(*result_word) > allocation.size) {
		fprintf(stderr, "allocation is too small for the test result\n");
		goto out_mapping;
	}
	result_word = mapping + result_offset;
	*result_word = 0;
	__sync_synchronize();

	event_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	if (event_fd < 0) {
		fprintf(stderr, "eventfd failed: %s\n", strerror(errno));
		goto out_mapping;
	}
	memset(&eventfd_request, 0, sizeof(eventfd_request));
	eventfd_request.eventfd = event_fd;
	eventfd_request.events = APE_LINUX_EVENT_ALL;
	if (ioctl(ape_fd, APE_LINUX_IOC_SET_EVENTFD, &eventfd_request) < 0) {
		fprintf(stderr, "SET_EVENTFD failed: %s\n", strerror(errno));
		goto out_eventfd;
	}

	memset(&boot, 0, sizeof(boot));
	boot.entry_iova = allocation.iova_base;
	boot.flags = APE_LINUX_BOOT_USE_VECTOR_TABLE;
	if (ioctl(ape_fd, APE_LINUX_IOC_BOOT, &boot) < 0) {
		fprintf(stderr, "BOOT failed: %s\n", strerror(errno));
		goto out_stop;
	}

	for (attempt = 0; attempt < 2000; attempt++) {
		__sync_synchronize();
		if (__atomic_load_n(result_word, __ATOMIC_ACQUIRE) == expected)
			break;
		usleep(1000);
	}

	if (__atomic_load_n(result_word, __ATOMIC_ACQUIRE) != expected) {
		fprintf(stderr,
			"A9 test timed out; result is 0x%08" PRIx32 "\n",
			__atomic_load_n(result_word, __ATOMIC_ACQUIRE));
		goto out_stop;
	}

	if (test_event_retry(ape_fd, event_fd, &event, &event_count)) {
		fprintf(stderr, "monitor-ready event timed out\n");
		goto out_stop;
	}
	total_events += event_count;
	if (check_monitor_event(&event))
		goto out_stop;
	if ((event.events & (APE_LINUX_EVENT_MONITOR_READY |
			     APE_LINUX_EVENT_CONSOLE_RX)) !=
	    (APE_LINUX_EVENT_MONITOR_READY | APE_LINUX_EVENT_CONSOLE_RX)) {
		fprintf(stderr, "monitor-ready events are missing\n");
		goto out_stop;
	}

	if (ape_console_host_attach(&console, mapping, allocation.size)) {
		fprintf(stderr, "invalid shared console header\n");
		goto out_stop;
	}
	count = ape_console_host_read(&console, received, sizeof(received));
	if (count != sizeof(banner) - 1 ||
	    memcmp(received, banner, sizeof(banner) - 1)) {
		fprintf(stderr, "unexpected monitor banner (%zd bytes)\n", count);
		goto out_stop;
	}

	for (round = 0; round < loopback_rounds; round++) {
		for (i = 0; i < sizeof(transmitted); i++)
			transmitted[i] = (uint8_t)(round * 31U + i);
		count = ape_console_host_write(&console, transmitted,
					   sizeof(transmitted));
		if (count != sizeof(transmitted)) {
			fprintf(stderr, "cannot fill console TX ring\n");
			goto out_stop;
		}
		if (ioctl(ape_fd, APE_LINUX_IOC_KICK_TX) < 0) {
			fprintf(stderr, "KICK_TX failed: %s\n", strerror(errno));
			goto out_stop;
		}
		if (wait_event(ape_fd, event_fd, &event, &event_count)) {
			fprintf(stderr, "console loopback event timed out\n");
			goto out_stop;
		}
		total_events += event_count;
		if (check_monitor_event(&event))
			goto out_stop;
		if (!(event.events & APE_LINUX_EVENT_CONSOLE_RX)) {
			fprintf(stderr, "console RX event is missing\n");
			goto out_stop;
		}
		count = ape_console_host_read(&console, received,
					      sizeof(received));
		if (count != sizeof(transmitted) ||
		    memcmp(received, transmitted, sizeof(transmitted))) {
			fprintf(stderr,
				"console loopback mismatch (%zd bytes)\n", count);
			goto out_stop;
		}
	}

	printf("Loaded:      %zu bytes\n", loaded);
	printf("Entry IOVA:  0x%08" PRIx64 "\n",
	       (uint64_t)boot.entry_iova);
	printf("A9 result:   0x%08" PRIx32 "\n", __atomic_load_n(result_word, __ATOMIC_ACQUIRE));
	printf("Console:     banner and %zu-byte loopback passed\n",
	       sizeof(transmitted) * loopback_rounds);
	printf("Mailbox:     0x%08" PRIx32 "\n", event.mailbox_data);
	printf("Eventfd:     %" PRIu64 " notification(s)\n", total_events);
	printf("GET_EVENT:   EFAULT retry passed\n");
	printf("Execution:   passed\n");
	ret = EXIT_SUCCESS;

out_stop:
	if (ioctl(ape_fd, APE_LINUX_IOC_STOP) < 0) {
		fprintf(stderr, "STOP failed: %s\n", strerror(errno));
		ret = EXIT_FAILURE;
	}
out_eventfd:
	if (event_fd >= 0) {
		memset(&eventfd_request, 0, sizeof(eventfd_request));
		eventfd_request.eventfd = -1;
		ioctl(ape_fd, APE_LINUX_IOC_SET_EVENTFD, &eventfd_request);
		close(event_fd);
	}
out_mapping:
	munmap(mapping, allocation.size);
out_dmabuf:
	close(allocation.dmabuf_fd);
	if (ioctl(ape_fd, APE_LINUX_IOC_FREE_RAM) < 0) {
		fprintf(stderr, "FREE_RAM failed: %s\n", strerror(errno));
		ret = EXIT_FAILURE;
	}
out_ape:
	close(ape_fd);
	return ret;
}

static void console_signal(int signal_number)
{
	(void)signal_number;
	console_stop = 1;
}

static int console_log_open(const char *path)
{
	int fd;

	fd = ape_log_file_open(path, 0);
	if (fd < 0)
		fprintf(stderr, "cannot open console log %s: %s\n", path,
			strerror(errno));
	return fd;
}

struct console_capture {
	const char *path;
	uint64_t size;
	int fd;
};

static void capture_console(struct console_capture *capture, const uint8_t *data,
			    size_t size)
{
	if (capture->fd < 0)
		return;
	if (size > APE_CONSOLE_LOG_LIMIT - capture->size) {
		if (ape_log_rotate(capture->path, &capture->fd))
			goto failed;
		capture->size = 0;
	}
	if (ape_write_all(capture->fd, data, size, &console_stop))
		goto failed;
	capture->size += size;
	return;

failed:
	fprintf(stderr, "cannot capture console log: %s\n", strerror(errno));
	if (capture->fd >= 0)
		close(capture->fd);
	capture->fd = -1;
}

static int console_drain(struct ape_device *device,
			 struct ape_console_host *console,
			 struct console_capture *capture)
{
	uint8_t buffer[512];
	ssize_t count;
	bool consumed = false;

	for (size_t budget = APE_LINUX_CONSOLE_RING_SIZE; budget && !console_stop;) {
		count = ape_console_host_read(console, buffer,
					      budget < sizeof(buffer) ? budget : sizeof(buffer));
		if (count < 0)
			return -1;
		if (!count)
			return consumed && ape_console_host_irq_ready(console) ?
				ape_device_kick(device, APE_LINUX_MBOX_CONSOLE_RX) : 0;
		consumed = true;
		budget -= count;
		capture_console(capture, buffer, (size_t)count);
		if (ape_write_all(STDOUT_FILENO, buffer, count, &console_stop))
			return -1;
	}
	return consumed && ape_console_host_irq_ready(console) ?
		ape_device_kick(device, APE_LINUX_MBOX_CONSOLE_RX) : 0;
}

static int console_service(struct ape_device *device, short events,
			   struct ape_console_host *console, struct console_capture *capture)
{
	struct ape_linux_event event;

	if (events & (POLLERR | POLLHUP | POLLNVAL))
		return -1;
	if ((events & POLLIN) &&
	    (ape_device_take_event(device, &event) || check_monitor_event(&event)))
		return -1;
	if (ape_device_monitor_failed(device)) {
		fprintf(stderr, "monitor published a failure\n");
		return -1;
	}
	if (console_drain(device, console, capture))
		return -1;
	return ape_device_flush_kicks(device) < 0 ? -1 : 0;
}

int ape_diagnostics_console(const char *path, uint64_t size,
			    const char *log_path)
{
	struct ape_device *device;
	struct ape_console_host console = { 0 };
	struct sigaction action = { 0 };
	struct termios saved_termios;
	struct termios raw_termios;
	struct pollfd pollfds[2];
	uint8_t input[256];
	void *mapping;
	size_t loaded;
	ssize_t count;
	ssize_t queued;
	size_t offset;
	int event_fd;
	struct console_capture capture = { .path = log_path, .fd = -1 };
	int ret = EXIT_FAILURE;
	int polled;
	bool terminal_raw = false;
	bool stdin_open = true;
	bool tx_empty;

	console_stop = 0;
	if (!size) {
		fprintf(stderr, "invalid allocation size\n");
		return EXIT_FAILURE;
	}
	device = ape_device_open();
	if (!device) {
		fprintf(stderr, "cannot open APE control device: %s\n", strerror(errno));
		return EXIT_FAILURE;
	}
	if (ape_device_allocate(device, size)) {
		fprintf(stderr, "cannot allocate and map A9 RAM: %s\n", strerror(errno));
		goto out_device;
	}
	mapping = ape_device_mapping(device);
	size = ape_device_size(device);
	ape_monitor_invalidate(mapping, size);
	if (ape_raw_image_load(path, mapping, size, &loaded))
		goto out_device;
	if (log_path) {
		capture.fd = console_log_open(log_path);
		if (capture.fd < 0)
			goto out_device;
	}
	if (ape_device_enable_events(device, APE_LINUX_EVENT_ALL)) {
		fprintf(stderr, "cannot register monitor events: %s\n", strerror(errno));
		goto out_device;
	}
	event_fd = ape_device_event_fd(device);
	if (ape_device_boot(device, ape_device_iova(device), 0)) {
		fprintf(stderr, "BOOT failed: %s\n", strerror(errno));
		goto out_device;
	}
	if (ape_device_wait_monitor(device, 2000) ||
	    ape_console_host_attach(&console, mapping, size)) {
		fprintf(stderr, "waiting for monitor readiness failed: %s\n", strerror(errno));
		goto out_device;
	}
	if (console_drain(device, &console, &capture))
		goto out_device;

	if (isatty(STDIN_FILENO) && !tcgetattr(STDIN_FILENO, &saved_termios)) {
		raw_termios = saved_termios;
		cfmakeraw(&raw_termios);
		if (!tcsetattr(STDIN_FILENO, TCSANOW, &raw_termios))
			terminal_raw = true;
	}
	action.sa_handler = console_signal;
	sigemptyset(&action.sa_mask);
	sigaction(SIGINT, &action, NULL);
	sigaction(SIGTERM, &action, NULL);
	sigaction(SIGHUP, &action, NULL);
	fprintf(stderr, "Connected to %zu-byte image; Ctrl-] exits.\n", loaded);

	while (!console_stop) {
		pollfds[0].fd = stdin_open ? STDIN_FILENO : -1;
		pollfds[0].events = POLLIN;
		pollfds[1].fd = event_fd;
		pollfds[1].events = POLLIN;
		polled = poll(pollfds, 2, 100);
		if (polled < 0) {
			if (errno == EINTR)
				continue;
			fprintf(stderr, "poll failed: %s\n", strerror(errno));
			goto out_terminal;
		}

		if (console_service(device, pollfds[1].revents, &console, &capture))
			goto out_terminal;

		if (!console_stop && stdin_open && (pollfds[0].revents & (POLLIN | POLLHUP))) {
			count = read(STDIN_FILENO, input, sizeof(input));
			if (count < 0 && errno == EINTR)
				continue;
			if (count <= 0) {
				stdin_open = false;
				continue;
			}
			for (offset = 0; offset < (size_t)count; offset++) {
				if (input[offset] == 0x1d) {
					console_stop = 1;
					break;
				}
			}
			count = offset;
			offset = 0;
			while (offset < (size_t)count && !console_stop) {
				queued = ape_console_host_write(&console,
					input + offset, count - offset);
				if (queued < 0)
					goto out_terminal;
				if (!queued) {
					struct pollfd waitfd = {
						.fd = event_fd,
						.events = POLLIN,
					};

					if (poll(&waitfd, 1, 100) < 0) {
						if (errno == EINTR)
							continue;
						goto out_terminal;
					}
					if (console_service(device, waitfd.revents, &console, &capture))
						goto out_terminal;
					continue;
				}
				offset += queued;
				if (ape_device_kick(device, APE_LINUX_MBOX_CONSOLE_RX)) {
					goto out_terminal;
				}
			}
		}

		if (!stdin_open) {
			if (ape_console_host_tx_empty(&console, &tx_empty))
				goto out_terminal;
			if (!tx_empty)
				continue;
			if (console_drain(device, &console, &capture))
				goto out_terminal;
			break;
		}
	}
	ret = EXIT_SUCCESS;

out_terminal:
	if (terminal_raw)
		tcsetattr(STDIN_FILENO, TCSANOW, &saved_termios);
out_device:
	if (capture.fd >= 0)
		close(capture.fd);
	if (ape_device_close(device)) {
		fprintf(stderr, "monitor teardown failed: %s\n", strerror(errno));
		ret = EXIT_FAILURE;
	}
	return ret;
}

static const char *state_name(uint32_t state)
{
	switch (state) {
	case APE_LINUX_STATE_OFF:
		return "off";
	case APE_LINUX_STATE_RESET:
		return "reset";
	case APE_LINUX_STATE_RAM_ALLOCATED:
		return "ram-allocated";
	case APE_LINUX_STATE_IMAGE_READY:
		return "image-ready";
	case APE_LINUX_STATE_RUNNING:
		return "running";
	case APE_LINUX_STATE_RAM_ALLOCATING:
		return "ram-allocating";
	default:
		return "unknown";
	}
}

static int open_ape(void)
{
	int fd = open(APE_DEVICE, O_RDWR | O_CLOEXEC);

	if (fd < 0)
		fprintf(stderr, "cannot open %s: %s\n", APE_DEVICE,
			strerror(errno));
	return fd;
}

int ape_diagnostics_info(void)
{
	static const char *const block_names[] = { "AMC", "AMISC", "ABRIDGE" };
	static const char *const clock_names[] = {
		"APE", "ADSP", "A9 bus", "A9 NEON", "APB-to-APE"
	};
	struct ape_linux_info info;
	int fd;
	unsigned int i;

	memset(&info, 0, sizeof(info));
	fd = open_ape();
	if (fd < 0)
		return EXIT_FAILURE;

	if (ioctl(fd, APE_LINUX_IOC_GET_INFO, &info) < 0) {
		fprintf(stderr, "GET_INFO failed: %s\n", strerror(errno));
		close(fd);
		return EXIT_FAILURE;
	}
	close(fd);

	printf("ABI version: %" PRIu32 "\n", info.abi_version);
	printf("State:       %s (%" PRIu32 ")\n", state_name(info.state),
	       info.state);
	printf("Features:    0x%08" PRIx32 "\n", info.features);
	printf("DMA mask:    0x%016" PRIx64 "\n", (uint64_t)info.dma_mask);
	printf("EVP:         0x%08" PRIx64 " + 0x%08" PRIx32 "\n",
	       (uint64_t)info.evp_base, info.evp_size);

	for (i = 0; i < 3; i++)
		printf("%-8s     0x%08" PRIx64 " + 0x%08" PRIx32 "\n",
		       block_names[i], (uint64_t)info.register_base[i],
		       info.register_size[i]);
	for (i = 0; i < APE_LINUX_CLOCK_COUNT; i++)
		printf("%-12s %" PRIu64 " Hz\n", clock_names[i],
		       (uint64_t)info.clock_rate_hz[i]);
	printf("%-12s %" PRIu64 " Hz\n", "A9 timer",
	       (uint64_t)info.timer_rate_hz);
	printf("%-12s %" PRIu64 " Hz (floor %" PRIu64 " Hz)\n", "EMC",
	       (uint64_t)info.emc_rate_hz, (uint64_t)info.emc_floor_hz);

	return info.abi_version == APE_LINUX_ABI_VERSION ?
		EXIT_SUCCESS : EXIT_FAILURE;
}

static const char *register_block_name(uint32_t block)
{
	switch (block) {
	case APE_LINUX_REG_AMC:
		return "amc";
	case APE_LINUX_REG_AMISC:
		return "amisc";
	case APE_LINUX_REG_ABRIDGE:
		return "abridge";
	default:
		return "unknown";
	}
}

int ape_diagnostics_read_reg(uint32_t block, uint32_t offset)
{
	struct ape_linux_reg_read request;
	int fd;

	memset(&request, 0, sizeof(request));
	if (block > APE_LINUX_REG_ABRIDGE) {
		fprintf(stderr, "invalid register block: %" PRIu32 "\n", block);
		return EXIT_FAILURE;
	}
	request.block = block;
	request.offset = offset;

	fd = open_ape();
	if (fd < 0)
		return EXIT_FAILURE;
	if (ioctl(fd, APE_LINUX_IOC_READ_REG, &request) < 0) {
		fprintf(stderr, "READ_REG failed: %s\n", strerror(errno));
		close(fd);
		return EXIT_FAILURE;
	}
	close(fd);

	printf("%s[0x%03" PRIx32 "] = 0x%08" PRIx32 "\n",
	       register_block_name(block), request.offset, request.value);
	return EXIT_SUCCESS;
}

