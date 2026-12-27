// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <linux/types.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/eventfd.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/syscall.h>
#include <unistd.h>

#include "ape_linux.h"

#define APE_DEVICE "/dev/ape-linux"
#define APE_MODULE "ape_linux_host"

static int unload_module(void)
{
	return syscall(SYS_delete_module, APE_MODULE, O_NONBLOCK);
}

int main(int argc, char **argv)
{
	struct ape_linux_eventfd eventfd_request = {
		.events = APE_LINUX_EVENT_ALL,
	};
	struct ape_linux_alloc_ram allocation = {
		.size = 4U << 20,
	};
	struct ape_linux_info info = { 0 };
	volatile uint32_t *mapping = MAP_FAILED;
	size_t final_word;
	int event_fd = -1;
	int ape_fd = -1;
	int reopened_fd = -1;
	int ret = EXIT_FAILURE;
	bool have_dmabuf = false;

	if (argc != 1) {
		fprintf(stderr, "Usage: %s\n", argv[0]);
		return EXIT_FAILURE;
	}
	if (geteuid() != 0) {
		fprintf(stderr, "ape-lifetime-test must run as root\n");
		return EXIT_FAILURE;
	}

	ape_fd = open(APE_DEVICE, O_RDWR | O_CLOEXEC);
	if (ape_fd < 0) {
		fprintf(stderr, "cannot open %s: %s\n", APE_DEVICE,
			strerror(errno));
		goto out;
	}
	if (ioctl(ape_fd, APE_LINUX_IOC_ALLOC_RAM, &allocation) < 0) {
		fprintf(stderr, "ALLOC_RAM failed: %s\n", strerror(errno));
		goto out;
	}
	have_dmabuf = true;
	mapping = mmap(NULL, allocation.size, PROT_READ | PROT_WRITE,
		       MAP_SHARED, allocation.dmabuf_fd, 0);
	if (mapping == MAP_FAILED) {
		fprintf(stderr, "DMA-buf mmap failed: %s\n", strerror(errno));
		goto out;
	}
	final_word = allocation.size / sizeof(*mapping) - 1;
	mapping[0] = 0x4c494645U;
	mapping[final_word] = 0x5354414cU;

	event_fd = eventfd(0, EFD_CLOEXEC | EFD_NONBLOCK);
	if (event_fd < 0) {
		fprintf(stderr, "eventfd failed: %s\n", strerror(errno));
		goto out;
	}
	eventfd_request.eventfd = event_fd;
	if (ioctl(ape_fd, APE_LINUX_IOC_SET_EVENTFD, &eventfd_request) < 0) {
		fprintf(stderr, "SET_EVENTFD failed: %s\n", strerror(errno));
		goto out;
	}

	/* Simulate abrupt apectl death; release must reset and detach state. */
	close(ape_fd);
	ape_fd = -1;
	close(event_fd);
	event_fd = -1;
	reopened_fd = open(APE_DEVICE, O_RDWR | O_CLOEXEC);
	if (reopened_fd < 0 ||
	    ioctl(reopened_fd, APE_LINUX_IOC_GET_INFO, &info) < 0) {
		fprintf(stderr, "device did not reopen after apectl close: %s\n",
			strerror(errno));
		goto out;
	}
	if (info.abi_version != APE_LINUX_ABI_VERSION ||
	    info.state != APE_LINUX_STATE_RESET) {
		fprintf(stderr,
			"unexpected post-apectl state: ABI %u, state %u\n",
			info.abi_version, info.state);
		goto out;
	}
	close(reopened_fd);
	reopened_fd = -1;
	if (mapping[0] != 0x4c494645U ||
	    mapping[final_word] != 0x5354414cU) {
		fprintf(stderr, "stale DMA-buf mapping lost its contents\n");
		goto out;
	}

	/* The VMA is now the last export reference and must pin module code. */
	close(allocation.dmabuf_fd);
	have_dmabuf = false;
	sync();
	errno = 0;
	if (!unload_module()) {
		fprintf(stderr, "module unloaded with a live DMA-buf mapping\n");
		mapping = MAP_FAILED;
		goto out;
	}
	if (errno != EBUSY && errno != EWOULDBLOCK) {
		fprintf(stderr, "live mapping blocked unload with %s\n",
			strerror(errno));
		goto out;
	}
	if (mapping[0] != 0x4c494645U ||
	    mapping[final_word] != 0x5354414cU) {
		fprintf(stderr, "mapping changed after rejected module unload\n");
		goto out;
	}
	munmap((void *)mapping, allocation.size);
	mapping = MAP_FAILED;
	sync();
	if (unload_module()) {
		fprintf(stderr, "module did not unload after final export release: %s\n",
			strerror(errno));
		goto out;
	}

	puts("ape-lifetime-test: apectl release reset and reopened device");
	puts("ape-lifetime-test: stale mapping remained valid and pinned module");
	puts("ape-lifetime-test: final export release permitted module unload");
	ret = EXIT_SUCCESS;

out:
	if (reopened_fd >= 0)
		close(reopened_fd);
	if (ape_fd >= 0)
		close(ape_fd);
	if (event_fd >= 0)
		close(event_fd);
	if (mapping != MAP_FAILED)
		munmap((void *)mapping, allocation.size);
	if (have_dmabuf)
		close(allocation.dmabuf_fd);
	return ret;
}
