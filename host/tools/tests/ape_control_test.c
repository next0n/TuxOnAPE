// SPDX-License-Identifier: BSD-3-Clause

#include "ape_attach_test.h"
#include "ape_control_host.h"

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int fail(const char *message)
{
	fprintf(stderr, "ape-control-selftest: %s\n", message);
	return EXIT_FAILURE;
}

int main(void)
{
	const size_t allocation_size =
		APE_CONTROL_OFFSET + APE_CONTROL_REGION_SIZE;
	struct ape_control_snapshot snapshot;
	struct ape_control_host control = { 0 };
	struct ape_control_shared *shared;
	uint32_t sequence;
	uint8_t *allocation;

	allocation = calloc(1, allocation_size);
	if (!allocation)
		return fail("allocation failed");
	if (!ape_control_host_initialize(allocation, allocation_size, 0) ||
	    !ape_control_host_initialize(allocation, allocation_size - 1, 7))
		return fail("invalid generation or truncated control region accepted");
	if (ape_control_host_initialize(allocation, allocation_size, 7) ||
	    ape_control_host_attach(&control, allocation, allocation_size))
		return fail("valid layout was rejected");
	shared = (void *)(allocation + APE_CONTROL_OFFSET);
	if (shared->generation != 7 ||
	    shared->header_size != sizeof(*shared))
		return fail("initial layout is incorrect");

	EXPECT_BAD_HEADER(shared->version, 1,
			  ape_control_host_attach(&control, allocation, allocation_size));

	ape_control_host_snapshot(&control, &snapshot);
	if (snapshot.state != APE_CONTROL_STATE_OFFLINE ||
	    snapshot.event_sequence != 0)
		return fail("initial guest state is incorrect");
	if (ape_control_host_request(&control, APE_CONTROL_COMMAND_POWEROFF,
				     &sequence) ||
	    sequence != 1 || shared->command != APE_CONTROL_COMMAND_POWEROFF ||
	    shared->sequence != sequence)
		return fail("poweroff request was not published");

	__atomic_store_n(&shared->state, APE_CONTROL_STATE_POWEROFF,
			 __ATOMIC_RELAXED);
	__atomic_store_n(&shared->acknowledged_sequence, sequence,
			 __ATOMIC_RELAXED);
	__atomic_store_n(&shared->event_sequence, 3, __ATOMIC_RELEASE);
	ape_control_host_snapshot(&control, &snapshot);
	if (snapshot.event_sequence || snapshot.state || snapshot.acknowledged_sequence)
		return fail("in-progress guest event escaped");
	__atomic_store_n(&shared->event_sequence, 4, __ATOMIC_RELEASE);
	ape_control_host_snapshot(&control, &snapshot);
	if (snapshot.state != APE_CONTROL_STATE_POWEROFF ||
	    snapshot.acknowledged_sequence != sequence ||
	    snapshot.event_sequence != 4)
		return fail("guest acknowledgement was not observed");

	shared->sequence = UINT32_MAX;
	if (ape_control_host_request(&control, APE_CONTROL_COMMAND_RESTART,
				     &sequence) || sequence != 1)
		return fail("sequence wrap did not skip zero");
	CHECK_CHANNEL_HEADER(shared,
		ape_control_host_attach(&control, allocation, allocation_size));
	EXPECT_BAD_HEADER(shared->generation, 0,
		ape_control_host_attach(&control, allocation, allocation_size));
	free(allocation);
	puts("ape-control-selftest: passed");
	return EXIT_SUCCESS;
}
