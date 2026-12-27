// SPDX-License-Identifier: BSD-3-Clause

#include "ape_control_host.h"

#include <errno.h>
#include <string.h>

_Static_assert(sizeof(struct ape_control_shared) == 192,
	       "control shared header size mismatch");

static int ape_control_layout_valid(
	const volatile struct ape_control_shared *shared)
{
	return __atomic_load_n(&shared->magic, __ATOMIC_ACQUIRE) ==
			APE_CONTROL_MAGIC &&
		shared->version == APE_CONTROL_VERSION &&
		shared->header_size == sizeof(*shared) &&
		shared->region_size == APE_CONTROL_REGION_SIZE &&
		shared->features == APE_CONTROL_FEATURE_LIFECYCLE &&
		shared->generation != 0;
}

int ape_control_host_initialize(void *allocation, size_t allocation_size,
				uint32_t generation)
{
	volatile struct ape_control_shared *shared;

	if (!allocation || !generation ||
	    allocation_size < APE_CONTROL_OFFSET + APE_CONTROL_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}

	shared = allocation + APE_CONTROL_OFFSET;
	memset((void *)shared, 0, APE_CONTROL_REGION_SIZE);
	shared->version = APE_CONTROL_VERSION;
	shared->header_size = sizeof(*shared);
	shared->region_size = APE_CONTROL_REGION_SIZE;
	shared->features = APE_CONTROL_FEATURE_LIFECYCLE;
	shared->generation = generation;
	__atomic_store_n(&shared->magic, APE_CONTROL_MAGIC, __ATOMIC_RELEASE);
	return 0;
}

int ape_control_host_attach(struct ape_control_host *control, void *allocation,
			    size_t allocation_size)
{
	volatile struct ape_control_shared *shared;

	if (!control || !allocation ||
	    allocation_size < APE_CONTROL_OFFSET + APE_CONTROL_REGION_SIZE) {
		errno = EINVAL;
		return -1;
	}
	shared = allocation + APE_CONTROL_OFFSET;
	if (!ape_control_layout_valid(shared)) {
		errno = EPROTO;
		return -1;
	}
	control->shared = shared;
	return 0;
}

int ape_control_host_request(struct ape_control_host *control,
			     uint32_t command, uint32_t *sequence)
{
	uint32_t next;

	if (!control || !control->shared ||
	    (command != APE_CONTROL_COMMAND_POWEROFF &&
	     command != APE_CONTROL_COMMAND_RESTART)) {
		errno = EINVAL;
		return -1;
	}
	next = __atomic_load_n(&control->shared->sequence, __ATOMIC_RELAXED) + 1;
	if (!next)
		next = 1;
	__atomic_store_n(&control->shared->command, command, __ATOMIC_RELAXED);
	__atomic_store_n(&control->shared->sequence, next, __ATOMIC_RELEASE);
	if (sequence)
		*sequence = next;
	return 0;
}

void ape_control_host_snapshot(const struct ape_control_host *control,
			       struct ape_control_snapshot *snapshot)
{
	uint32_t before;
	uint32_t after;

	before = __atomic_load_n(&control->shared->event_sequence,
				 __ATOMIC_ACQUIRE);
	if (before & 1U)
		goto pending;
	snapshot->state = __atomic_load_n(&control->shared->state, __ATOMIC_RELAXED);
	snapshot->acknowledged_sequence = __atomic_load_n(
		&control->shared->acknowledged_sequence, __ATOMIC_RELAXED);
	snapshot->error = __atomic_load_n(&control->shared->error, __ATOMIC_RELAXED);
	__atomic_thread_fence(__ATOMIC_ACQUIRE);
	after = __atomic_load_n(&control->shared->event_sequence, __ATOMIC_RELAXED);
	if (before != after)
		goto pending;
	snapshot->event_sequence = after;
	return;

pending:
	memset(snapshot, 0, sizeof(*snapshot));
}
