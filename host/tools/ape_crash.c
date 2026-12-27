// SPDX-License-Identifier: BSD-3-Clause

#include "ape_crash_host.h"

#include <errno.h>
#include <stdbool.h>
#include <string.h>

_Static_assert(sizeof(struct ape_crash_shared) == 256,
	       "crash shared header size mismatch");

static int ape_crash_layout_valid(
	const volatile struct ape_crash_shared *shared)
{
	return __atomic_load_n(&shared->magic, __ATOMIC_ACQUIRE) ==
			APE_CRASH_MAGIC &&
		shared->version == APE_CRASH_VERSION &&
		shared->header_size == sizeof(*shared) &&
		shared->region_size == APE_CRASH_REGION_SIZE &&
		shared->features == APE_CRASH_FEATURES &&
		shared->generation != 0 &&
		shared->description_offset == APE_CRASH_DESCRIPTION_OFFSET &&
		shared->description_size == APE_CRASH_DESCRIPTION_SIZE &&
		shared->log_offset == APE_CRASH_LOG_OFFSET &&
		shared->log_size == APE_CRASH_LOG_SIZE;
}

int ape_crash_host_initialize(void *allocation, size_t allocation_size,
			      uint32_t generation)
{
	volatile struct ape_crash_shared *shared;

	if (!allocation || !generation ||
	    allocation_size < APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}
	shared = allocation + APE_CRASH_OFFSET;
	memset((void *)shared, 0, APE_CRASH_REGION_SIZE);
	shared->version = APE_CRASH_VERSION;
	shared->header_size = sizeof(*shared);
	shared->region_size = APE_CRASH_REGION_SIZE;
	shared->features = APE_CRASH_FEATURES;
	shared->generation = generation;
	shared->description_offset = APE_CRASH_DESCRIPTION_OFFSET;
	shared->description_size = APE_CRASH_DESCRIPTION_SIZE;
	shared->log_offset = APE_CRASH_LOG_OFFSET;
	shared->log_size = APE_CRASH_LOG_SIZE;
	__atomic_store_n(&shared->magic, APE_CRASH_MAGIC, __ATOMIC_RELEASE);
	return 0;
}

int ape_crash_host_attach(struct ape_crash_host *crash, void *allocation,
			  size_t allocation_size)
{
	volatile struct ape_crash_shared *shared;

	if (!crash || !allocation ||
	    allocation_size < APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}
	shared = allocation + APE_CRASH_OFFSET;
	if (!ape_crash_layout_valid(shared)) {
		errno = EPROTO;
		return -1;
	}
	crash->shared = shared;
	crash->region = (volatile uint8_t *)shared;
	crash->generation = shared->generation;
	crash->last_sequence = 0;
	return 0;
}

static bool crash_payload_valid(const struct ape_crash_shared *header)
{
	uint32_t flags = header->flags;
	const uint32_t known = APE_CRASH_FLAG_REGISTERS_VALID |
		APE_CRASH_FLAG_LOG_VALID | APE_CRASH_FLAG_LOG_TRUNCATED |
		APE_CRASH_FLAG_DESCRIPTION_VALID | APE_CRASH_FLAG_REGISTERS_FROM_OOPS;

	return !(flags & ~known) &&
		(!(flags & APE_CRASH_FLAG_REGISTERS_FROM_OOPS) ||
		 ((flags & APE_CRASH_FLAG_REGISTERS_VALID) &&
		  header->type == APE_CRASH_TYPE_PANIC)) &&
		(!(flags & APE_CRASH_FLAG_LOG_TRUNCATED) ||
		 (flags & APE_CRASH_FLAG_LOG_VALID)) &&
		((flags & APE_CRASH_FLAG_LOG_VALID) || !header->log_length) &&
		((flags & APE_CRASH_FLAG_DESCRIPTION_VALID) || !header->description_length) &&
		header->description_length <= APE_CRASH_DESCRIPTION_SIZE &&
		header->log_length <= APE_CRASH_LOG_SIZE;
}

int ape_crash_host_snapshot(struct ape_crash_host *crash,
			    struct ape_crash_snapshot *snapshot)
{
	uint32_t after;
	uint32_t before;
	unsigned int attempt;
	bool valid;

	if (!crash || !crash->shared || !crash->region || !snapshot) {
		errno = EINVAL;
		return -1;
	}
	for (attempt = 0; attempt < 3; attempt++) {
		before = __atomic_load_n(&crash->shared->sequence,
					 __ATOMIC_ACQUIRE);
		if (!before || before == crash->last_sequence)
			return 0;
		if (before & 1U)
			continue;
		memcpy(&snapshot->header, (const void *)crash->shared,
		       sizeof(snapshot->header));
		valid = ape_crash_layout_valid(&snapshot->header) &&
			snapshot->header.generation == crash->generation &&
			snapshot->header.sequence == before &&
			snapshot->header.type >= APE_CRASH_TYPE_OOPS &&
			snapshot->header.type <= APE_CRASH_TYPE_PANIC &&
			crash_payload_valid(&snapshot->header);
		if (valid) {
			memcpy(snapshot->description,
			       (const void *)(crash->region + APE_CRASH_DESCRIPTION_OFFSET),
			       snapshot->header.description_length);
			snapshot->description[snapshot->header.description_length] = '\0';
			memcpy(snapshot->log,
			       (const void *)(crash->region + APE_CRASH_LOG_OFFSET),
			       snapshot->header.log_length);
			snapshot->log[snapshot->header.log_length] = '\0';
		}
		__atomic_thread_fence(__ATOMIC_ACQUIRE);
		after = __atomic_load_n(&crash->shared->sequence,
					__ATOMIC_ACQUIRE);
		if (before != after || after & 1U)
			continue;
		if (!valid) {
			errno = EPROTO;
			return -1;
		}
		crash->last_sequence = after;
		return 1;
	}
	errno = EAGAIN;
	return -1;
}
