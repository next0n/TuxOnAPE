// SPDX-License-Identifier: BSD-3-Clause

#define _GNU_SOURCE

#include "ape_ring.h"
#include "ape_services_host.h"

#include <errno.h>
#include <string.h>
#include <sys/random.h>
#include <time.h>

_Static_assert(sizeof(struct ape_services_shared) == 256,
	       "services shared header size mismatch");

static int ape_services_layout_valid(
	const volatile struct ape_services_shared *shared)
{
	return __atomic_load_n(&shared->magic, __ATOMIC_ACQUIRE) ==
			APE_SERVICES_MAGIC &&
		shared->version == APE_SERVICES_VERSION &&
		shared->header_size == sizeof(*shared) &&
		shared->region_size == APE_SERVICES_REGION_SIZE &&
		shared->features == APE_SERVICES_FEATURES &&
		shared->generation != 0 &&
		shared->entropy_offset == APE_SERVICES_ENTROPY_OFFSET &&
		shared->entropy_size == APE_SERVICES_ENTROPY_SIZE;
}

int ape_services_host_attach(struct ape_services_host *services,
			     void *allocation, size_t allocation_size)
{
	volatile struct ape_services_shared *shared;

	if (!services || !allocation ||
	    allocation_size < APE_SERVICES_OFFSET + APE_SERVICES_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}
	shared = allocation + APE_SERVICES_OFFSET;
	if (!ape_services_layout_valid(shared)) {
		errno = EPROTO;
		return -1;
	}
	services->shared = shared;
	services->entropy = (volatile uint8_t *)shared + shared->entropy_offset;
	return 0;
}

int ape_services_host_update_time(struct ape_services_host *services)
{
	struct timespec realtime;
	struct timespec monotonic;
	uint64_t seconds;
	uint32_t sequence;

	if (!services || !services->shared) {
		errno = EINVAL;
		return -1;
	}
	if (clock_gettime(CLOCK_REALTIME, &realtime) ||
	    clock_gettime(CLOCK_MONOTONIC, &monotonic))
		return -1;

	sequence = __atomic_load_n(&services->shared->time_sequence,
				   __ATOMIC_RELAXED);
	if (sequence & 1U)
		sequence++;
	__atomic_store_n(&services->shared->time_sequence, sequence + 1,
			 __ATOMIC_RELEASE);
	/* Publish the odd sequence before any payload stores. */
	__atomic_thread_fence(__ATOMIC_RELEASE);
	seconds = realtime.tv_sec;
	services->shared->realtime_seconds_low = (uint32_t)seconds;
	services->shared->realtime_seconds_high = (uint32_t)(seconds >> 32);
	services->shared->realtime_nanoseconds = realtime.tv_nsec;
	seconds = monotonic.tv_sec;
	services->shared->monotonic_seconds_low = (uint32_t)seconds;
	services->shared->monotonic_seconds_high = (uint32_t)(seconds >> 32);
	services->shared->monotonic_nanoseconds = monotonic.tv_nsec;
	__atomic_store_n(&services->shared->time_sequence, sequence + 2,
			 __ATOMIC_RELEASE);
	return 0;
}

int ape_services_host_refill_entropy(struct ape_services_host *services,
				     bool *published)
{
	uint8_t random[256];
	uint32_t producer;
	uint32_t consumer;
	uint32_t available;
	uint32_t used;
	uint32_t count;
	uint32_t index;
	ssize_t result;

	if (published)
		*published = false;
	if (!services || !services->shared || !services->entropy) {
		errno = EINVAL;
		return -1;
	}
	producer = __atomic_load_n(&services->shared->entropy_producer,
				   __ATOMIC_RELAXED);
	consumer = __atomic_load_n(&services->shared->entropy_consumer,
				   __ATOMIC_ACQUIRE);
	if (!ape_ring_occupancy(producer, consumer, APE_SERVICES_ENTROPY_SIZE, &used)) {
		errno = EPROTO;
		return -1;
	}
	available = APE_SERVICES_ENTROPY_SIZE - used;
	while (available) {
		count = available < sizeof(random) ? available : sizeof(random);
		do {
			result = getrandom(random, count, 0);
		} while (result < 0 && errno == EINTR);
		if (result < 0) {
			__atomic_add_fetch(&services->shared->entropy_failures, 1,
					   __ATOMIC_RELAXED);
			return -1;
		}
		if (!result) {
			errno = EIO;
			return -1;
		}
		for (index = 0; index < (uint32_t)result; index++)
			services->entropy[(producer + index) &
					  (APE_SERVICES_ENTROPY_SIZE - 1)] =
				random[index];
		producer += result;
		available -= result;
		__atomic_store_n(&services->shared->entropy_producer, producer,
				 __ATOMIC_RELEASE);
		if (published)
			*published = true;
	}
	return 0;
}

int ape_services_host_initialize(void *allocation, size_t allocation_size,
				 uint32_t generation)
{
	volatile struct ape_services_shared *shared;
	struct ape_services_host services;

	if (!allocation || !generation ||
	    allocation_size < APE_SERVICES_OFFSET + APE_SERVICES_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}
	shared = allocation + APE_SERVICES_OFFSET;
	memset((void *)shared, 0, APE_SERVICES_REGION_SIZE);
	shared->version = APE_SERVICES_VERSION;
	shared->header_size = sizeof(*shared);
	shared->region_size = APE_SERVICES_REGION_SIZE;
	shared->features = APE_SERVICES_FEATURES;
	shared->generation = generation;
	shared->entropy_offset = APE_SERVICES_ENTROPY_OFFSET;
	shared->entropy_size = APE_SERVICES_ENTROPY_SIZE;
	__atomic_store_n(&shared->magic, APE_SERVICES_MAGIC, __ATOMIC_RELEASE);
	if (ape_services_host_attach(&services, allocation, allocation_size) ||
	    ape_services_host_update_time(&services) ||
	    ape_services_host_refill_entropy(&services, NULL)) {
		__atomic_store_n(&shared->magic, 0, __ATOMIC_RELEASE);
		return -1;
	}
	return 0;
}
