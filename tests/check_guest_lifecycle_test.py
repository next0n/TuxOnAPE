#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Compile guest lifecycle request and terminal publication against stubs."""

from tempfile import TemporaryDirectory
from pathlib import Path

from check_guest_services_test import compile_case
from check_shared_ordering import ROOT, function, patched_files

FIXTURES = r"""
#include <assert.h>
#include <errno.h>
#include <setjmp.h>
#include <stdint.h>
#include <stddef.h>
#include <stdbool.h>
#include <stdio.h>
#include <inttypes.h>
#include "@CONTROL@"
typedef uint32_t u32;
struct work_struct { int unused; };
struct ape_control {
    struct work_struct request_work;
    struct ape_control_shared *shared;
    u32 pending_command, observed_sequence;
    bool ready;
    int publication_lock;
};
#define container_of(p, t, m) ((t *)((char *)(p) - offsetof(t, m)))
#define raw_spin_lock_irqsave(lock, flags) ((void)(lock), (flags) = 0)
#define raw_spin_unlock_irqrestore(lock, flags) ((void)(lock), (void)(flags))
#define smp_load_acquire(p) (*(p))
#define READ_ONCE(x) (x)
#define WRITE_ONCE(x, v) ((x) = (v))
#define dev_info(...) ((void)0)
#define dev_err(...) ((void)0)
#define APE_DOORBELL_CONTROL 1
static jmp_buf terminal;
static unsigned poweroffs, reboots, notifications;
static u32 readl(u32 *p) { return *p; }
static void writel(u32 value, u32 *p) { *p = value; }
static void rmb(void) {}
static void wmb(void) {}
static _Noreturn void wfi(void) { longjmp(terminal, 1); }
static void orderly_poweroff(bool force) { assert(force); poweroffs++; }
static void orderly_reboot(void) { reboots++; }
static void ape_doorbell_ring(int channel)
{
    assert(channel == APE_DOORBELL_CONTROL);
    notifications++;
}
struct ape_control_snapshot { u32 state, acknowledged_sequence, error, event_sequence; };
struct ape_generation {
    bool lifecycle_ready, control_attached, guest_stopped, shutdown_requested;
    u32 control_event_sequence, shutdown_sequence;
    struct ape_control_shared *control;
    struct ape_control_snapshot control_snapshot;
};
enum { APE_GENERATION_CONTINUE, APE_GENERATION_STOPPED, APE_GENERATION_RESTART };
static void ape_control_host_snapshot(struct ape_control_shared **p,
                                      struct ape_control_snapshot *out)
{
    struct ape_control_shared *s = *p;
    *out = (struct ape_control_snapshot) {
        s->state, s->acknowledged_sequence, s->error, s->event_sequence
    };
}
"""

CASES = r"""
static struct ape_control_shared shared;
static struct ape_control guest = { .shared = &shared };
static struct ape_generation host = { .control_attached = true, .control = &shared };
int main(void)
{
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE);
    assert(!host.lifecycle_ready);
    ape_control_process_request(&guest.request_work);
    assert(!notifications && !poweroffs && !reboots);
    shared.sequence = UINT32_MAX;
    shared.command = 99;
    shared.event_sequence = UINT32_MAX - 1;
    ape_control_process_request(&guest.request_work);
    assert(!notifications && !guest.observed_sequence);
    guest.ready = true;
    ape_control_process_request(&guest.request_work);
    assert(shared.state == APE_CONTROL_STATE_FAILED && shared.error == EINVAL);
    assert(shared.acknowledged_sequence == UINT32_MAX && shared.event_sequence == 2);
    assert(process_control_state(&host) == -1);
    ape_control_process_request(&guest.request_work);
    assert(notifications == 1);
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE);

    shared.sequence = 1;
    shared.command = APE_CONTROL_COMMAND_POWEROFF;
    ape_control_process_request(&guest.request_work);
    ape_control_process_request(&guest.request_work);
    assert(poweroffs == 1 && reboots == 0);
    host.shutdown_requested = true;
    host.shutdown_sequence = 1;
    /* A following writer has stored state but has not committed its marker. */
    shared.state = APE_CONTROL_STATE_RESTART;
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE);
    if (!setjmp(terminal))
        ape_control_finish(&guest, APE_CONTROL_STATE_RESTART, APE_CONTROL_COMMAND_RESTART);
    assert(shared.acknowledged_sequence == 0 && shared.error == 0);
    assert(process_control_state(&host) == APE_GENERATION_RESTART);
    if (!setjmp(terminal))
        ape_control_finish(&guest, APE_CONTROL_STATE_POWEROFF, APE_CONTROL_COMMAND_POWEROFF);
    assert(shared.acknowledged_sequence == 1);
    assert(process_control_state(&host) == APE_GENERATION_STOPPED);
    shared.state = APE_CONTROL_STATE_READY;
    shared.event_sequence += 2;
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE);
    assert(host.lifecycle_ready);
    assert(host.guest_stopped);

    /* A new region with an incompatible guest has no READY publication. */
    shared = (struct ape_control_shared) { 0 };
    host = (struct ape_generation) { .control_attached = true, .control = &shared };
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE && !host.lifecycle_ready);
    shared.state = APE_CONTROL_STATE_READY;
    shared.event_sequence = 2;
    assert(process_control_state(&host) == APE_GENERATION_CONTINUE && host.lifecycle_ready);
}
"""


def main():
    path = "drivers/soc/ape/ape-control.c"
    guest = patched_files((path,))[path]
    host = (ROOT / "host/tools/ape_session.c").read_text()
    functions = [
        (guest, "ape_control_publish", "void ape_control_publish(struct ape_control *control, u32 state, u32 acknowledged_sequence, u32 error)"),
        (guest, "ape_control_finish", "int ape_control_finish(struct ape_control *control, u32 state, u32 matching_command)"),
        (guest, "ape_control_process_request", "void ape_control_process_request(struct work_struct *work)"),
        (host, "process_control_state", "int process_control_state(struct ape_generation *generation)"),
    ]
    contents = FIXTURES.replace("@CONTROL@", str(ROOT / "include/ape_control.h"))
    for source, name, signature in functions:
        contents += f"\nstatic {signature} {{\n{function(source, name)}\n}}\n"
    with TemporaryDirectory() as directory:
        compile_case(Path(directory), "lifecycle", contents + CASES)
    print("Guest lifecycle sequencing and host transition handling: passed")


if __name__ == "__main__":
    main()
