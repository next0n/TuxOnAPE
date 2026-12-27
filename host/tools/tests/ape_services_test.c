// SPDX-License-Identifier: BSD-3-Clause

#include "ape_attach_test.h"
#include "ape_services_host.h"

#include <errno.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

static int fail(const char *message)
{
	fprintf(stderr, "ape-services-selftest: %s\n", message);
	return EXIT_FAILURE;
}

int main(void)
{
	const size_t allocation_size =
		APE_SERVICES_OFFSET + APE_SERVICES_REGION_SIZE;
	struct ape_services_host services = { 0 };
	struct ape_services_shared *shared;
	uint32_t initial_sequence;
	uint32_t initial_producer;
	uint8_t *allocation;
	bool published;

	allocation = calloc(1, allocation_size);
	if (!allocation)
		return fail("allocation failed");
	if (ape_services_host_initialize(allocation, allocation_size, 9) ||
	    ape_services_host_attach(&services, allocation, allocation_size))
		return fail("valid layout was rejected");
	shared = (void *)(allocation + APE_SERVICES_OFFSET);
	if (shared->generation != 9 || shared->header_size != sizeof(*shared) ||
	    shared->entropy_producer != APE_SERVICES_ENTROPY_SIZE)
		return fail("initial layout is incorrect");
	if (!shared->realtime_seconds_low && !shared->realtime_seconds_high)
		return fail("host wall clock was not published");

	initial_sequence = shared->time_sequence;
	if ((initial_sequence & 1U) ||
	    ape_services_host_update_time(&services) ||
	    shared->time_sequence != initial_sequence + 2)
		return fail("time sequence update is incorrect");

	initial_producer = shared->entropy_producer;
	shared->entropy_consumer = initial_producer - 128;
	if (ape_services_host_refill_entropy(&services, &published) ||
	    !published || shared->entropy_producer != initial_producer +
		(APE_SERVICES_ENTROPY_SIZE - 128))
		return fail("entropy refill did not publish all available space");
	shared->entropy_consumer = shared->entropy_producer -
		APE_SERVICES_ENTROPY_SIZE - 1;
	errno = 0;
	if (!ape_services_host_refill_entropy(&services, NULL) || errno != EPROTO)
		return fail("invalid entropy counters were accepted");

	CHECK_CHANNEL_HEADER(shared,
		ape_services_host_attach(&services, allocation, allocation_size));
	EXPECT_BAD_HEADER(shared->generation, 0,
		ape_services_host_attach(&services, allocation, allocation_size));
	EXPECT_BAD_HEADER(shared->entropy_offset, 0,
		ape_services_host_attach(&services, allocation, allocation_size));
	EXPECT_BAD_HEADER(shared->entropy_size, 0,
		ape_services_host_attach(&services, allocation, allocation_size));
	free(allocation);
	puts("ape-services-selftest: passed");
	return EXIT_SUCCESS;
}
