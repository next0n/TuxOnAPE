// SPDX-License-Identifier: BSD-3-Clause
#ifndef APE_ATTACH_TEST_H
#define APE_ATTACH_TEST_H

#include <errno.h>
#include <stdint.h>

/* Change one header field at a time, preserving the valid baseline. */
#define EXPECT_BAD_HEADER(field, invalid, attach) do { \
	uint32_t saved = (field); \
	(field) = (invalid); \
	errno = 0; \
	if ((attach) != -1 || errno != EPROTO) \
		return fail("expected EPROTO for " #field " = " #invalid); \
	(field) = saved; \
} while (0)

#define CHECK_CHANNEL_HEADER(header, attach) do { \
	EXPECT_BAD_HEADER((header)->magic, 0, attach); \
	EXPECT_BAD_HEADER((header)->version, (header)->version + 1, attach); \
	EXPECT_BAD_HEADER((header)->header_size, 0, attach); \
	EXPECT_BAD_HEADER((header)->region_size, 0, attach); \
	EXPECT_BAD_HEADER((header)->features, (header)->features | (1U << 31), attach); \
	EXPECT_BAD_HEADER((header)->features, 0, attach); \
} while (0)

#endif
