// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include <errno.h>
#include <fcntl.h>
#include <inttypes.h>
#include <pthread.h>
#include <sched.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <unistd.h>

#include "ape_linux.h"

#define APE_DEVICE "/dev/ape-linux"

struct allocation_worker {
	int fd;
	uint64_t size;
	unsigned int *ready;
	unsigned int *start;
	struct ape_linux_alloc_ram request;
	int result;
	int error;
};

static void *allocate_ram(void *argument)
{
	struct allocation_worker *worker = argument;

	memset(&worker->request, 0, sizeof(worker->request));
	worker->request.size = worker->size;
	__atomic_add_fetch(worker->ready, 1, __ATOMIC_RELEASE);
	while (!__atomic_load_n(worker->start, __ATOMIC_ACQUIRE))
		sched_yield();
	worker->result = ioctl(worker->fd, APE_LINUX_IOC_ALLOC_RAM,
			       &worker->request);
	worker->error = worker->result ? errno : 0;
	return NULL;
}

static int run_round(int fd, uint64_t size, unsigned int round)
{
	struct allocation_worker workers[2];
	pthread_t threads[2];
	unsigned int ready = 0;
	unsigned int start = 0;
	unsigned int successes = 0;
	unsigned int created = 0;
	unsigned int i;
	int ret = -1;

	memset(workers, 0, sizeof(workers));
	for (i = 0; i < 2; i++) {
		workers[i].fd = fd;
		workers[i].size = size;
		workers[i].ready = &ready;
		workers[i].start = &start;
		if (pthread_create(&threads[i], NULL, allocate_ram,
				   &workers[i])) {
			fprintf(stderr,
				"cannot start allocation worker %u\n", i);
			goto out_threads;
		}
		created++;
	}

	while (__atomic_load_n(&ready, __ATOMIC_ACQUIRE) != 2)
		sched_yield();
	__atomic_store_n(&start, 1, __ATOMIC_RELEASE);
	for (i = 0; i < 2; i++)
		pthread_join(threads[i], NULL);
	created = 0;
	for (i = 0; i < 2; i++) {
		if (!workers[i].result) {
			successes++;
			continue;
		}
		if (workers[i].error != EBUSY) {
			fprintf(stderr,
				"round %u worker %u failed with %s, expected EBUSY\n",
				round, i, strerror(workers[i].error));
			goto out_fds;
		}
	}
	if (successes != 1) {
		fprintf(stderr, "round %u produced %u successful allocations\n",
			round, successes);
		goto out_fds;
	}
	ret = 0;

out_fds:
	for (i = 0; i < 2; i++)
		if (!workers[i].result)
			close(workers[i].request.dmabuf_fd);
	if (ioctl(fd, APE_LINUX_IOC_FREE_RAM) < 0) {
		fprintf(stderr, "round %u FREE_RAM failed: %s\n", round,
			strerror(errno));
		ret = -1;
	}
	return ret;

out_threads:
	__atomic_store_n(&start, 1, __ATOMIC_RELEASE);
	for (i = 0; i < created; i++)
		pthread_join(threads[i], NULL);
	return ret;
}

static int test_timer_guard(int fd, uint64_t size)
{
	struct ape_linux_alloc_ram allocation = { .size = size };
	struct ape_linux_boot boot = {
		.flags = APE_LINUX_BOOT_USE_VECTOR_TABLE,
	};
	struct ape_linux_info info = { 0 };
	uint32_t *vectors;
	unsigned int i;
	int ret = -1;

	if (ioctl(fd, APE_LINUX_IOC_GET_INFO, &info) < 0) {
		fprintf(stderr, "GET_INFO failed: %s\n", strerror(errno));
		return -1;
	}
	if (!(info.features & APE_LINUX_FEATURE_CLOCK_INFO) ||
	    !(info.features & APE_LINUX_FEATURE_CLOCK_CONFIG) ||
	    !info.timer_rate_hz || info.timer_rate_hz >= UINT32_MAX) {
		fprintf(stderr, "driver returned an unusable timer rate\n");
		return -1;
	}
	if (ioctl(fd, APE_LINUX_IOC_ALLOC_RAM, &allocation) < 0) {
		fprintf(stderr, "timer test ALLOC_RAM failed: %s\n",
			strerror(errno));
		return -1;
	}
	/* Every vector parks the core if reset is mistakenly released. */
	vectors = mmap(NULL, 4096, PROT_READ | PROT_WRITE,
		       MAP_SHARED, allocation.dmabuf_fd, 0);
	if (vectors == MAP_FAILED) {
		perror("timer test mmap");
		goto out;
	}
	for (i = 0; i < 8; i++)
		vectors[i] = 0xeafffffeU; /* ARM branch to the current instruction. */
	if (munmap(vectors, 4096)) {
		perror("timer test munmap");
		goto out;
	}
	boot.entry_iova = allocation.iova_base;
	boot.timer_rate_hz = info.timer_rate_hz + 1;
	errno = 0;
	if (ioctl(fd, APE_LINUX_IOC_BOOT, &boot) == 0) {
		fprintf(stderr, "driver accepted a mismatched timer rate\n");
		ioctl(fd, APE_LINUX_IOC_STOP);
	} else if (errno != ESTALE) {
		fprintf(stderr,
			"mismatched timer rate failed with %s, expected ESTALE\n",
			strerror(errno));
	} else {
		ret = 0;
	}
out:
	close(allocation.dmabuf_fd);
	if (ioctl(fd, APE_LINUX_IOC_FREE_RAM) < 0) {
		fprintf(stderr, "timer test FREE_RAM failed: %s\n",
			strerror(errno));
		ret = -1;
	}
	return ret;
}

int main(int argc, char **argv)
{
	uint64_t size = 64U << 20;
	unsigned long rounds = 10;
	char *end;
	unsigned long i;
	int fd;

	if (argc > 3) {
		fprintf(stderr, "Usage: %s [SIZE [ROUNDS]]\n", argv[0]);
		return EXIT_FAILURE;
	}
	if (argc >= 2) {
		errno = 0;
		size = strtoull(argv[1], &end, 0);
		if (errno || *end || !size) {
			fprintf(stderr, "invalid allocation size: %s\n",
				argv[1]);
			return EXIT_FAILURE;
		}
	}
	if (argc == 3) {
		errno = 0;
		rounds = strtoul(argv[2], &end, 0);
		if (errno || *end || !rounds) {
			fprintf(stderr, "invalid round count: %s\n", argv[2]);
			return EXIT_FAILURE;
		}
	}

	fd = open(APE_DEVICE, O_RDWR | O_CLOEXEC);
	if (fd < 0) {
		fprintf(stderr, "cannot open %s: %s\n", APE_DEVICE,
			strerror(errno));
		return EXIT_FAILURE;
	}
	for (i = 1; i <= rounds; i++) {
		if (run_round(fd, size, i)) {
			close(fd);
			return EXIT_FAILURE;
		}
	}
	if (test_timer_guard(fd, size)) {
		close(fd);
		return EXIT_FAILURE;
	}
	close(fd);
	printf("ape-alloc-race-test: %lu rounds passed at %" PRIu64 " bytes\n",
	       rounds, size);
	printf("ape-alloc-race-test: mismatched timer boot rejected\n");
	return EXIT_SUCCESS;
}
