// SPDX-License-Identifier: BSD-3-Clause

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include "ape_linux.h"

#define APE_DEVICE "/dev/ape-linux"

static int expect_ioctl_error(int fd, unsigned long command, void *argument,
			      int expected, const char *name)
{
	errno = 0;
	if (ioctl(fd, command, argument) == 0) {
		fprintf(stderr, "%s unexpectedly succeeded\n", name);
		return -1;
	}
	if (errno != expected) {
		fprintf(stderr, "%s failed with %s, expected %s\n", name,
			strerror(errno), strerror(expected));
		return -1;
	}
	return 0;
}

int main(int argc, char **argv)
{
	struct ape_linux_alloc_ram allocation = { .size = 4U << 20 };
	struct ape_linux_alloc_ram malformed = { 0 };
	struct ape_linux_boot boot = { 0 };
	struct ape_linux_eventfd eventfd_request = { 0 };
	struct ape_linux_info info = { 0 };
	struct ape_linux_kick kick = { 0 };
	struct ape_linux_reg_read register_read = { 0 };
	uint64_t maximum = 64U << 20;
	int expect_iova_exhaustion = 0;
	void *mapping;
	char *end;
	int fd;

	if (argc > 3) {
		fprintf(stderr, "Usage: %s [MAXIMUM_SIZE [iova-exhaustion]]\n",
			argv[0]);
		return EXIT_FAILURE;
	}
	if (argc == 3) {
		if (strcmp(argv[2], "iova-exhaustion")) {
			fprintf(stderr, "unknown test mode: %s\n", argv[2]);
			return EXIT_FAILURE;
		}
		expect_iova_exhaustion = 1;
	}
	if (argc >= 2) {
		errno = 0;
		maximum = strtoull(argv[1], &end, 0);
		if (errno || *end || !maximum) {
			fprintf(stderr, "invalid maximum size: %s\n", argv[1]);
			return EXIT_FAILURE;
		}
	}
	if (geteuid() != 0) {
		fprintf(stderr, "ape-ioctl-fault-test must run as root\n");
		return EXIT_FAILURE;
	}

	fd = open(APE_DEVICE, O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "cannot open %s: %s\n", APE_DEVICE,
			strerror(errno));
		return EXIT_FAILURE;
	}
	if (ioctl(fd, APE_LINUX_IOC_GET_INFO, &info) < 0 ||
	    info.state != APE_LINUX_STATE_RESET) {
		fprintf(stderr, "device did not begin in reset state\n");
		goto fail;
	}
	if (expect_ioctl_error(fd, _IO('Z', 0), NULL, ENOTTY,
			       "foreign ioctl") ||
	    expect_ioctl_error(fd, _IO(APE_LINUX_IOC_MAGIC, 0x7f), NULL,
			       ENOTTY, "unknown APE ioctl"))
		goto fail;

	register_read.reserved = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_READ_REG, &register_read,
			       EINVAL, "READ_REG reserved field"))
		goto fail;
	memset(&register_read, 0, sizeof(register_read));
	register_read.block = 99;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_READ_REG, &register_read,
			       EINVAL, "READ_REG invalid block"))
		goto fail;
	register_read.block = APE_LINUX_REG_ABRIDGE;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_READ_REG, &register_read,
			       EPERM, "READ_REG ABRIDGE outside allowlist"))
		goto fail;
	register_read.block = APE_LINUX_REG_AMISC;
	register_read.offset = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_READ_REG, &register_read,
			       EPERM, "READ_REG unlisted AMISC byte offset"))
		goto fail;
	register_read.offset = 0;
	if (ioctl(fd, APE_LINUX_IOC_READ_REG, &register_read) < 0) {
		perror("READ_REG allowlisted AMISC register");
		goto fail;
	}

	malformed.flags = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &malformed,
			       EINVAL, "ALLOC_RAM flags"))
		goto fail;
	memset(&malformed, 0, sizeof(malformed));
	malformed.reserved[3] = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &malformed,
			       EINVAL, "ALLOC_RAM reserved field"))
		goto fail;
	memset(&malformed, 0, sizeof(malformed));
	malformed.size = maximum + (uint64_t)sysconf(_SC_PAGESIZE);
	if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &malformed,
			       EINVAL, "ALLOC_RAM policy limit"))
		goto fail;
	memset(&malformed, 0, sizeof(malformed));
	malformed.size = UINT64_MAX;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &malformed,
			       EINVAL, "ALLOC_RAM size overflow"))
		goto fail;

	eventfd_request.eventfd = -2;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_SET_EVENTFD, &eventfd_request,
			       EINVAL, "SET_EVENTFD invalid fd"))
		goto fail;
	eventfd_request.eventfd = 0;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_SET_EVENTFD, &eventfd_request,
			       EINVAL, "SET_EVENTFD empty mask"))
		goto fail;
	kick.reserved = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_KICK, &kick, EINVAL,
			       "KICK reserved field"))
		goto fail;
	kick.reserved = 0;
	kick.events = APE_LINUX_MBOX_CRASH;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_KICK, &kick, EINVAL,
			       "KICK guest-only event"))
		goto fail;

	if (expect_ioctl_error(fd, APE_LINUX_IOC_KICK_TX, NULL, EPIPE,
			       "KICK_TX while reset is asserted"))
		goto fail;

	boot.flags = 2;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_BOOT, &boot, EINVAL,
			       "BOOT flags"))
		goto fail;
	memset(&boot, 0, sizeof(boot));
	boot.reserved[0] = 1;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_BOOT, &boot, EINVAL,
			       "BOOT reserved field"))
		goto fail;
	if (expect_iova_exhaustion) {
		if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &allocation,
				       ERANGE, "ALLOC_RAM IOVA exhaustion"))
			goto fail;
		if (ioctl(fd, APE_LINUX_IOC_GET_INFO, &info) < 0 ||
		    info.state != APE_LINUX_STATE_RESET) {
			fprintf(stderr, "IOVA rejection did not restore reset state\n");
			goto fail;
		}
		close(fd);
		puts("ape-ioctl-fault-test: IOVA exhaustion rejected safely");
		return EXIT_SUCCESS;
	}

	if (ioctl(fd, APE_LINUX_IOC_ALLOC_RAM, &allocation) < 0) {
		fprintf(stderr, "valid ALLOC_RAM failed: %s\n", strerror(errno));
		goto fail;
	}
	mapping = mmap(NULL, (size_t)sysconf(_SC_PAGESIZE), PROT_READ,
		       MAP_SHARED, allocation.dmabuf_fd, allocation.size);
	if (mapping != MAP_FAILED || errno != EINVAL) {
		fprintf(stderr, "out-of-range DMA-buf mmap was accepted\n");
		if (mapping != MAP_FAILED)
			munmap(mapping, (size_t)sysconf(_SC_PAGESIZE));
		goto fail_allocation;
	}
	memset(&malformed, 0, sizeof(malformed));
	malformed.size = allocation.size;
	if (expect_ioctl_error(fd, APE_LINUX_IOC_ALLOC_RAM, &malformed,
			       EBUSY, "second ALLOC_RAM"))
		goto fail_allocation;

	memset(&boot, 0, sizeof(boot));
	boot.entry_iova = allocation.iova_base - sizeof(uint32_t);
	if (expect_ioctl_error(fd, APE_LINUX_IOC_BOOT, &boot, ERANGE,
			       "BOOT entry below RAM"))
		goto fail_allocation;
	boot.flags = APE_LINUX_BOOT_USE_VECTOR_TABLE;
	boot.entry_iova = allocation.iova_base + allocation.size - sizeof(uint32_t);
	if (expect_ioctl_error(fd, APE_LINUX_IOC_BOOT, &boot, ERANGE,
			       "BOOT vector table overflow"))
		goto fail_allocation;

	if (ioctl(fd, APE_LINUX_IOC_FREE_RAM) < 0) {
		fprintf(stderr, "FREE_RAM failed: %s\n", strerror(errno));
		goto fail_allocation;
	}
	close(allocation.dmabuf_fd);
	if (ioctl(fd, APE_LINUX_IOC_GET_INFO, &info) < 0 ||
	    info.state != APE_LINUX_STATE_RESET) {
		fprintf(stderr, "device did not return to reset state\n");
		goto fail;
	}
	close(fd);
	puts("ape-ioctl-fault-test: malformed requests rejected");
	puts("ape-ioctl-fault-test: RAM and IOVA bounds preserved");
	return EXIT_SUCCESS;

fail_allocation:
	ioctl(fd, APE_LINUX_IOC_FREE_RAM);
	close(allocation.dmabuf_fd);
fail:
	close(fd);
	return EXIT_FAILURE;
}
