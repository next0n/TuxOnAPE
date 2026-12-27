// SPDX-License-Identifier: BSD-3-Clause
#ifndef APE_RECORD_H
#define APE_RECORD_H

#include <limits.h>
#include <stdbool.h>

int ape_record_open(const char *path, char temporary[PATH_MAX]);
int ape_record_finish(const char *path, const char *temporary, int fd,
		      int failure, bool sync);

#endif
