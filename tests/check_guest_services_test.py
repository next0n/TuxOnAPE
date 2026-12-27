#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Compile the tracked guest RTC reader against scripted snapshot changes.

Apply only the services file's patch hunks in a temporary directory. This
tests the resulting function rather than a separately maintained algorithm;
neither the kernel checkout nor existing build artifacts are modified.
The harness checks protocol/control flow, not ARM memory ordering.
"""

import os
from pathlib import Path
import shlex
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SOURCE = 'drivers/soc/ape/ape-services.c'

HARNESS = r'''
#include <assert.h>
#include <errno.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>
typedef uint32_t u32;
typedef uint64_t u64;
#define NSEC_PER_SEC 1000000000U
struct shared { u32 sequence, low, high, nanos; };
#define time_sequence sequence
#define realtime_seconds_low low
#define realtime_seconds_high high
#define realtime_nanoseconds nanos
struct ape_services { struct shared *shared; };
struct device { struct ape_services *data; };
struct rtc_time { u64 seconds; };
static struct shared shared;
struct step { size_t offset; u32 value; };
static const struct step *steps;
static size_t position, length, relaxations, conversions;
#define S(field, value) { offsetof(struct shared, field), value }
static void *dev_get_drvdata(struct device *dev) { return dev->data; }
static void cpu_relax(void) { assert(++relaxations < 10); }
static void rmb(void) {}
static u32 readl(const u32 *address)
{
    assert(position < length);
    assert((const char *)address - (const char *)&shared ==
           (ptrdiff_t)steps[position].offset);
    return steps[position++].value;
}
static void rtc_time64_to_tm(u64 seconds, struct rtc_time *tm)
{ conversions++; tm->seconds = seconds; }
'''

CASES = r'''
static void run(const struct step *input, size_t count, int expected,
                u64 seconds, size_t spins)
{
    struct ape_services services = { &shared };
    struct device dev = { &services };
    struct rtc_time tm = { UINT64_MAX };
    steps = input; length = count; position = relaxations = conversions = 0;
    assert(ape_services_read_time(&dev, &tm) == expected);
    assert(position == length && relaxations == spins);
    assert(conversions == (expected == 0 ? 1U : 0U));
    if (!expected) assert(tm.seconds == seconds);
}
int main(void)
{
    const struct step odd[] = {
        S(sequence, 1), S(sequence, 3), S(sequence, 4),
        S(low, 5), S(high, 1), S(nanos, 123), S(sequence, 4)
    };
    const struct step changed[] = {
        S(sequence, 2), S(low, 10), S(high, 0), S(nanos, 1), S(sequence, 4),
        S(sequence, 4), S(low, 20), S(high, 0), S(nanos, 2), S(sequence, 5),
        S(sequence, 6), S(low, 30), S(high, 0), S(nanos, 3), S(sequence, 6)
    };
    const struct step invalid[] = {
        S(sequence, 2), S(low, 10), S(high, 0),
        S(nanos, NSEC_PER_SEC), S(sequence, 2)
    };
    struct device absent = { NULL };
    struct rtc_time tm;
    run(odd, sizeof(odd) / sizeof(*odd), 0, (1ULL << 32) | 5, 2);
    run(changed, sizeof(changed) / sizeof(*changed), 0, 30, 0);
    run(invalid, sizeof(invalid) / sizeof(*invalid), -EIO, 0, 0);
    assert(ape_services_read_time(&absent, &tm) == -ENODEV);
    puts("Guest RTC snapshot retries and validation: passed");
    return 0;
}
'''

ENTROPY = r'''
#include <assert.h>
#include <errno.h>
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
typedef uint32_t u32;
typedef uint8_t u8;
#define APE_SERVICES_ENTROPY_SIZE 8U
#define APE_DOORBELL_SERVICES 1
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define min(a,b) ((a) < (b) ? (a) : (b))
struct layout { u32 entropy_requests, entropy_producer, entropy_consumer; };
struct hwrng { int unused; };
struct ape_services { struct hwrng hwrng; struct layout *shared; u8 *entropy; };
static int ring_error, wait_error;
static unsigned int waits;
static u32 readl(u32 *p) { return *p; }
static u8 readb(u8 *p) { return *p; }
static void writel(u32 value, u32 *p) { *p = value; }
static void mb(void) {}
static int ape_doorbell_ring(int channel)
{
    assert(channel == APE_DOORBELL_SERVICES);
    return ring_error;
}
static int simulate_wait(struct ape_services *services)
{
    waits++;
    if (wait_error)
        return wait_error;
    services->shared->entropy_producer = 2;
    return 0;
}
#define wait_event_interruptible(queue, condition) simulate_wait(services)
'''

ENTROPY_CASES = r'''
int main(void)
{
    struct layout shared = { .entropy_requests = UINT32_MAX };
    u8 ring[8] = { 17, 91 };
    u8 output[2] = { 0 };
    struct ape_services services = { .shared = &shared, .entropy = ring };
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, false) == 0);
    assert(shared.entropy_requests == 1 && waits == 0);
    ring_error = -EIO;
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, true) == -EIO);
    assert(waits == 0 && shared.entropy_consumer == 0);
    ring_error = 0;
    wait_error = -EINTR;
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, true) == -EINTR);
    assert(waits == 1 && shared.entropy_consumer == 0);
    wait_error = 0;
    assert(ape_services_hwrng_read(&services.hwrng, output, 1, true) == 1);
    assert(output[0] == 17 && shared.entropy_consumer == 1 && waits == 2);
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, false) == 1);
    assert(output[0] == 91 && shared.entropy_consumer == 2);
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, false) == 0);
    shared.entropy_producer = 11;
    assert(ape_services_hwrng_read(&services.hwrng, output, 2, false) == -EIO);
    assert(shared.entropy_consumer == 2);
}
'''


def compile_case(temporary, name, contents):
    test = temporary / (name + '.c')
    test.write_text(contents)
    binary = temporary / name
    subprocess.run(shlex.split(os.environ.get('HOSTCC', 'cc')) +
                   ['-std=c11', '-O2', '-Wall', '-Wextra', '-Werror',
                    str(test), '-o', str(binary)], check=True)
    subprocess.run([str(binary)], check=True)


def main():
    with tempfile.TemporaryDirectory(prefix='ape-services-test-') as directory:
        temporary = Path(directory)
        (temporary / SOURCE).parent.mkdir(parents=True)
        for patch in sorted((ROOT / 'guest/kernel/patches').glob('*.patch')):
            for body in patch.read_text().split('\ndiff --git ')[1:]:
                diff = 'diff --git ' + body + '\n'
                if not diff.startswith('diff --git a/' + SOURCE + ' b/' + SOURCE + '\n'):
                    continue
                subprocess.run(['patch', '--batch', '-p1', '-d', directory],
                               input=diff, universal_newlines=True,
                               stdout=subprocess.PIPE, check=True)
        source = (temporary / SOURCE).read_text()
        start = source.index('static int ape_services_read_time(')
        end = source.index('\n}\n', start) + 3
        compile_case(temporary, 'snapshot', HARNESS + source[start:end] + CASES)
        start = source.index('static int ape_services_request_entropy(')
        end = source.index('static int ape_services_doorbell(', start)
        compile_case(temporary, 'entropy', ENTROPY + source[start:end] + ENTROPY_CASES)
        print("Guest entropy interruption, notification failure and refill: passed")


if __name__ == '__main__':
    main()
