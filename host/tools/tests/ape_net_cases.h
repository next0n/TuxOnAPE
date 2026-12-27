/* SPDX-License-Identifier: BSD-3-Clause */
#ifndef APE_NET_CASES_H
#define APE_NET_CASES_H

#include <stdbool.h>
#include <stdint.h>

static const struct {
	uint32_t length;
	uint32_t previous_sequence;
	uint32_t flags;
	uint32_t reserved;
	bool valid;
} descriptor_cases[] = {
	{ 0, 0, APE_NET_DESC_READY, 0, false },
	{ 1, 0, APE_NET_DESC_READY, 0, false },
	{ 13, 0, APE_NET_DESC_READY, 0, false },
	{ 64, 1, APE_NET_DESC_READY, 0, false },
	{ 64, 0, 0, 0, false },
	{ 64, 0, APE_NET_DESC_READY | 2U, 0, false },
	{ 64, 0, APE_NET_DESC_READY, 1, false },
	{ APE_NET_MAX_FRAME_SIZE + 1, 0, APE_NET_DESC_READY, 0, false },
	{ 14, 0, APE_NET_DESC_READY, 0, true },
	{ APE_NET_MAX_FRAME_SIZE, 0, APE_NET_DESC_READY, 0, true },
};

#endif
