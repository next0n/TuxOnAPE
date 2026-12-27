// SPDX-License-Identifier: BSD-3-Clause
#ifndef APE_RING_H
#define APE_RING_H

#include <stdbool.h>
#include <stdint.h>

/* Callers sample the counters with their protocol's required ordering. */
static inline bool ape_ring_occupancy(uint32_t producer, uint32_t consumer,
				      uint32_t capacity, uint32_t *used)
{
	*used = producer - consumer;
	return *used <= capacity;
}

#endif
