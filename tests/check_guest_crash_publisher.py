#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run the patched guest crash publisher against a controlled shared region."""

import os
from pathlib import Path
import shlex
import subprocess
from tempfile import TemporaryDirectory

from check_abi import ROOT, patched_files
from check_guest_transports import extract

PRELUDE = r"""
#include <assert.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>
#include "ape_crash.h"

#define __iomem
#define U32_MAX UINT32_MAX
#define ARRAY_SIZE(array) (sizeof(array) / sizeof((array)[0]))
#define container_of(ptr, type, field) ((type *)((char *)(ptr) - offsetof(type, field)))
#define READ_ONCE(value) (value)
#define WRITE_ONCE(value, assigned) ((value) = (assigned))
#define lower_32_bits(value) ((uint32_t)(value))
#define upper_32_bits(value) ((uint32_t)((value) >> 32))
#define KMSG_DUMP_OOPS 1
#define KMSG_DUMP_PANIC 2
#define APE_DOORBELL_CRASH (1U << 10)

typedef uint32_t u32;
typedef uint64_t u64;
struct kmsg_dumper { int unused; };
struct kmsg_dump_iter { int unused; };
struct kmsg_dump_detail { int reason; const char *description; };
struct ape_crash {
    struct kmsg_dumper dumper;
    struct ape_crash_shared *shared;
    int publishing, notify_work;
    bool registers_valid;
    struct { u32 uregs[18]; } last_regs;
    char last_description[64];
    char log_buffer[APE_CRASH_LOG_SIZE];
    void *log, *description;
    u32 die_error, trap, signal;
};
static struct { char comm[16]; } task = { "task" };
#define current (&task)
static struct ape_crash_shared shared;
static unsigned int hints, work, barriers;
static bool log_available;
static int atomic_cmpxchg(int *value, int from, int to)
{
    int old = *value;
    if (old == from)
        *value = to;
    return old;
}
#define atomic_set(pointer, value) (*(pointer) = (value))
#define raw_smp_processor_id() 0
#define task_pid_nr(task) 42
#define ktime_get_boottime_seconds() ((u64)3)
#define readl(pointer) (*(pointer))
#define writel(value, pointer) (*(pointer) = (value))
#define memcpy_toio memcpy
#define kmsg_dump_rewind(iterator) ((void)(iterator))

static const char *kmsg_dump_reason_str(int reason)
{
    return reason == KMSG_DUMP_PANIC ? "panic" : "oops";
}
static bool kmsg_dump_get_buffer(struct kmsg_dump_iter *iter, bool syslog,
                                 char *buffer, size_t limit, size_t *length)
{
    (void)iter;
    (void)syslog;
    if (!log_available)
        return false;
    memset(buffer, 'a', limit);
    *length = limit;
    return true;
}
static void ape_crash_dump(struct kmsg_dumper *, struct kmsg_dump_detail *);
static struct kmsg_dumper *nested_dumper;
static unsigned int nested_attempts;

static void wmb(void)
{
    assert(shared.sequence & 1);
    barriers++;
    if (nested_dumper) {
        struct kmsg_dumper *dumper = nested_dumper;
        struct kmsg_dump_detail panic = { KMSG_DUMP_PANIC, "nested panic" };
        u32 unstable_sequence = shared.sequence;

        nested_dumper = NULL;
        nested_attempts++;
        ape_crash_dump(dumper, &panic);
        assert(shared.sequence == unstable_sequence);
        assert(shared.type == APE_CRASH_TYPE_OOPS);
        assert(!hints && !work);
    }
}
static void ape_doorbell_ring(u32 hint)
{
    assert(hint == APE_DOORBELL_CRASH && !(shared.sequence & 1));
    hints++;
}
static void schedule_work(int *item)
{
    assert(item && !(shared.sequence & 1));
    work++;
}
"""

CASES = r"""
int main(void)
{
    char description[APE_CRASH_DESCRIPTION_SIZE], log[APE_CRASH_LOG_SIZE];
    struct ape_crash crash = {
        .shared = &shared, .description = description, .log = log,
        .registers_valid = true, .last_regs.uregs = { [15] = 0x1234 },
    };
    struct kmsg_dump_detail oops = { KMSG_DUMP_OOPS, "oops fixture" };
    struct kmsg_dump_detail panic = { KMSG_DUMP_PANIC, "panic fixture" };

    nested_dumper = &crash.dumper;
    log_available = true;
    ape_crash_dump(&crash.dumper, &oops);
    assert(shared.sequence == 2 && shared.type == APE_CRASH_TYPE_OOPS);
    assert(shared.registers[15] == 0x1234 && !crash.registers_valid);
    assert(shared.flags & APE_CRASH_FLAG_LOG_TRUNCATED);
    assert(shared.log_length == sizeof(log) && log[sizeof(log) - 1] == 'a');

    assert(nested_attempts == 1 && work == 1 && !hints && barriers == 1);
    assert(!crash.publishing);

    shared.sequence = UINT32_MAX - 1;
    log_available = false;
    crash.registers_valid = true;
    ape_crash_dump(&crash.dumper, &panic);
    assert(shared.sequence == 2 && shared.type == APE_CRASH_TYPE_PANIC);
    assert(!shared.registers[15] && !shared.log_length && !crash.registers_valid);
    assert(shared.flags == APE_CRASH_FLAG_DESCRIPTION_VALID);
    assert(shared.description_length == strlen(panic.description));
    assert(!memcmp(description, panic.description, shared.description_length));
    assert(work == 1 && hints == 1 && barriers == 2);
}
"""


def main():
    name = "drivers/soc/ape/ape-crash.c"
    publisher = extract(patched_files((name,))[name], "ape_crash_dump")
    with TemporaryDirectory() as work:
        source = Path(work) / "publisher.c"
        binary = source.with_suffix("")
        source.write_text(PRELUDE + publisher + CASES)
        subprocess.run(shlex.split(os.environ.get("CC", "cc")) + [
            "-Wall", "-Wextra", "-Werror", "-Wno-sign-compare",
            "-I", str(ROOT / "include"), "-o", str(binary), str(source),
        ], check=True)
        subprocess.run([str(binary)], check=True)
    print("Guest crash publication, overwrite, wrap and reentrancy: passed")


if __name__ == "__main__":
    main()
