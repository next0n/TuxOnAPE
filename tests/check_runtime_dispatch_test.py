#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise the runtime output dispatch with a backpressured TAP stub."""

import os
import shlex
import subprocess
import time
from tempfile import TemporaryDirectory
from pathlib import Path

from check_shared_ordering import ROOT, function

PRELUDE = r"""
#include <unistd.h>
#include <assert.h>
#include <inttypes.h>
#include <stdint.h>
#include <stdbool.h>
#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/types.h>
#include "ape_linux.h"
#define TEST_MAPPING_SIZE 0x3000U
#define APE_NET_QUEUE_SIZE 4
struct ape_tap { int fd, net; unsigned char pending[4]; size_t pending_length; };
struct ape_session { struct ape_tap *tap; void *terminal, *device, *mapping; void *crash_snapshot; };
static int tap_drains, console_drains, delivered;
static int stop_error, bind_error, capture_error, flush_error, order;
static bool stopping, irq_ready = true;
static int ape_device_stop(void *device)
{
    assert(device && (order == 0 || order == 1));
    order = 1;
    if (stop_error == 1) {
        stop_error = 0;
        return -1;
    }
    return stop_error;
}
static size_t ape_device_size(void *device)
{
    assert(device);
    return TEST_MAPPING_SIZE;
}
static int ape_terminal_bind(void *terminal, void *mapping, size_t size)
{
    assert(terminal && mapping && size == TEST_MAPPING_SIZE && order == 1);
    order = 2;
    errno = bind_error;
    return bind_error ? -1 : 0;
}
static int ape_terminal_discard_input(void *terminal)
{
    assert(terminal && order == 3);
    return flush_error;
}
struct ape_image_policy {
    const char *monitor_path, *kernel_path, *dtb_path, *initrd_path;
    const char *command_line, *nfs_export_path, *nfs_root_path, *crash_log_path;
    uint32_t timer_rate_hz;
};
struct ape_generation {
    uint32_t number, control_event_sequence, shutdown_sequence;
    bool console_established, lifecycle_ready, shutdown_requested, control_attached, guest_stopped;
    int layout, control, services, crash;
};
static bool ape_device_reset_confirmed(void *device) { assert(device); return order >= 2; }
static unsigned int final_observations;
static void final_crash_observation(struct ape_session *session,
                                    struct ape_generation *generation,
                                    const char *path)
{
    assert(session && generation && !path && order >= 2 && order <= 3);
    final_observations++;
}
static int prep_error;
static int ape_device_drain_events(void *device)
{
    assert(device && order == 3);
    order = 4;
    return 0;
}
static uint32_t ape_device_iova(void *device) { assert(device); return 42; }
static bool old_publications_absent(void *mapping)
{
    char *bytes = mapping;
    const struct ape_linux_console_shared *console = (void *)(bytes + APE_LINUX_CONSOLE_OFFSET);
    const struct ape_linux_crash_record *crash = (void *)(bytes + APE_LINUX_CRASH_OFFSET);
    const struct ape_linux_boot_desc *desc = (void *)(bytes + APE_LINUX_BOOT_DESC_OFFSET);
    return !console->flags && !console->magic && !crash->magic && !desc->magic;
}
static int ape_linux_image_load(void *mapping, uint64_t size, uint64_t iova,
                                const char *monitor, const char *kernel, const char *dtb,
                                const char *initrd, const char *cmdline, const char *share,
                                const char *root, uint32_t rate, int *layout)
{
    assert(mapping && size == TEST_MAPPING_SIZE && iova == 42 && layout && order == 4);
    assert(!monitor && !kernel && !dtb && !initrd && !cmdline && !share && !root && !rate);
    assert(old_publications_absent(mapping));
    order = 5;
    return prep_error;
}
static int initialize(void *mapping, uint64_t size, uint32_t generation)
{
    assert(mapping && size == TEST_MAPPING_SIZE && generation == 1 && order == 5);
    return 0;
}
static int attach(int *endpoint, void *mapping, uint64_t size)
{
    assert(endpoint && mapping && size == TEST_MAPPING_SIZE);
    return 0;
}
#define ape_control_host_initialize initialize
#define ape_control_host_attach attach
#define ape_services_host_initialize initialize
#define ape_services_host_attach attach
#define ape_crash_host_initialize initialize
#define ape_crash_host_attach attach
static int ape_tap_reset(struct ape_tap *tap, void *map, size_t size, uint32_t gen)
{
    assert(!tap && map && size == TEST_MAPPING_SIZE && gen == 1 && order == 5);
    order = 6;
    return 0;
}
static bool blocked = true, no_net_frames, console_idle;
static bool net_failed;
static bool ape_net_host_failed(int *net) { assert(net); return net_failed; }
static ssize_t ape_net_host_read(int *net, void *out, size_t size)
{
    assert(net && out && size);
    if (no_net_frames)
        return 0;
    tap_drains++;
    return 1;
}
static ssize_t simulated_write(int fd, const void *buf, size_t size)
{
    assert(fd == 7 && buf && size == 1);
    if (blocked) {
        errno = EAGAIN;
        return -1;
    }
    return size;
}
#define write simulated_write
struct queue { size_t offset, length; unsigned char *data; };
struct ape_terminal {
    bool bound, previous_cr;
    int master_fd, log_fd, console;
    uint64_t log_limit;
    struct queue output;
};
static unsigned int produced;
static struct ape_terminal live_console = { .bound = true, .master_fd = -1, .log_fd = -1 };
static bool continuous_console;
static ssize_t ape_console_host_read(int *console, void *out, size_t count)
{
    assert(console && count);
    memset(out, 0, count);
    produced += count;
    assert(produced <= 2 * APE_LINUX_CONSOLE_RING_SIZE);
    return count;
}
static bool ape_console_host_irq_ready(int *console) { return console && irq_ready; }
static int capture_log(struct ape_terminal *terminal, const uint8_t *input, size_t count)
{ (void)terminal; (void)input; (void)count; return 0; }
static int queue_reserve(struct queue *queue, size_t count)
{ (void)queue; (void)count; assert(false); return -1; }
static int pty_flush_output(struct ape_terminal *terminal)
{ (void)terminal; assert(false); return -1; }
static int real_terminal_capture(struct ape_terminal *terminal, uint32_t *kick_events);
static unsigned int queued = APE_NET_QUEUE_SIZE + 1;
static int tap_read_error;
static ssize_t simulated_read(int fd, void *buffer, size_t count)
{
    assert(fd == 7 && buffer && count);
    if (tap_read_error) {
        errno = tap_read_error;
        return -1;
    }
    if (queued) {
        queued--;
        return 1;
    }
    errno = EAGAIN;
    return -1;
}
#define read simulated_read
#define APE_NET_BUFFER_SIZE 32
static int ape_terminal_capture(void *terminal, uint32_t *kicks)
{
    assert(terminal && !*kicks);
    console_drains++;
    if (console_idle)
        return 0;
    if (continuous_console)
        return real_terminal_capture(&live_console, kicks);
    if (stopping) {
        assert(order == 2);
        order = 3;
        if (capture_error)
            return -1;
    }
    *kicks = irq_ready ? APE_LINUX_MBOX_CONSOLE_RX : 0;
    return 1;
}
static int ape_kick_a9(void *device, uint32_t kicks)
{
    assert(device && (kicks == APE_LINUX_MBOX_CONSOLE_RX || kicks == APE_LINUX_MBOX_NET_TX_SPACE));
    if (kicks == APE_LINUX_MBOX_CONSOLE_RX) delivered++;
    return 0;
}
static int cleanup_step;
static void ape_tap_mark_failed(struct ape_tap *tap, uint32_t *kicks)
{
    assert(tap && !tap->pending_length && !*kicks && !order && !cleanup_step);
    cleanup_step++;
    *kicks = APE_LINUX_MBOX_NET_TX_SPACE;
}
static bool ape_device_running(void *device) { assert(device); return true; }
static void ape_tap_destroy(struct ape_tap *tap)
{
    assert(tap && order == 2 && cleanup_step++ == 1);
}
static void ape_terminal_destroy(void *terminal)
{
    assert(terminal && cleanup_step++ == 2);
}
static int ape_device_close(void *device)
{
    assert(device && cleanup_step++ == 3);
    return 0;
}
static int ape_status_publish_final(const char *path, const char *state,
                                   uint32_t generation, const char *why,
                                   bool reset_confirmed)
{
    assert(!path && !strcmp(state, "failed") && generation == 7 &&
           !strcmp(why, "setup-failed") && reset_confirmed && cleanup_step++ == 4);
    return 0;
}
struct ape_session_options { const char *status_path, *crash_log_path; };

"""

GATE_PRELUDE = r"""
#include <errno.h>
#include <stdio.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
static int gate_error, console_stop, sleeps;
static uint64_t now;
static uint64_t monotonic_milliseconds(void) { return now; }
static int simulated_access(const char *path, int mode)
{
    assert(path && mode == F_OK);
    errno = gate_error;
    return gate_error ? -1 : 0;
}
static int simulated_sleep(const struct timespec *delay, struct timespec *remaining)
{
    assert(delay && !remaining);
    sleeps++;
    now += 30000;
    return 0;
}
#define access simulated_access
#define nanosleep simulated_sleep
"""

MAIN = r"""
int main(void)
{
    int endpoint;
    struct ape_tap tap = { .fd = 7 };
    static uint32_t map[TEST_MAPPING_SIZE / sizeof(uint32_t)];
    struct ape_linux_boot_desc *rejected =
        (void *)((char *)map + APE_LINUX_BOOT_DESC_OFFSET);
    rejected->magic = APE_LINUX_BOOT_MAGIC;
    rejected->version = APE_LINUX_BOOT_VERSION;
    rejected->header_size = sizeof(*rejected) - 1;
    rejected->state = APE_LINUX_BOOT_ERROR;
    rejected->error = APE_LINUX_BOOT_ERROR_HEADER;
    report_monitor_failure(map, sizeof(map));
    memset(map, 0, sizeof(map));
    struct ape_session session = { &tap, &endpoint, &endpoint, map, NULL };
    assert(drain_runtime_output(&session) == 1);
    assert(drain_runtime_output(&session) == 1);
    assert(tap_drains == 1 && console_drains == 2 && delivered == 2);
    blocked = false;
    assert(drain_runtime_output(&session) == 1);
    assert(tap_drains == APE_NET_QUEUE_SIZE && console_drains == 3 && delivered == 3);
    tap.pending_length = 1;
    no_net_frames = console_idle = true;
    assert(drain_runtime_output(&session) == 0 && !tap.pending_length);
    tap.pending_length = 1;
    net_failed = true;
    uint32_t failure_kicks = 0;
    assert(ape_tap_drain(&tap, &failure_kicks) == -1 && errno == EPIPE && !tap.pending_length);
    tap.pending_length = 1;
    bind_error = ENODATA;
    assert(dispatch_until_failure(session) == EXIT_FAILURE);
    assert(cleanup_step == 5 && final_observations == 1);
    order = bind_error = 0;
    final_observations = 0;
    net_failed = false;
    no_net_frames = console_idle = false;
    assert(!tap_discard_input(&tap) && queued == 1);
    assert(!tap_discard_input(&tap) && !queued);
    tap_read_error = EINTR;
    assert(!tap_discard_input(&tap));
    tap_read_error = EIO;
    assert(tap_discard_input(&tap) == -1);
    tap_read_error = 0;
    continuous_console = true;
    irq_ready = false;
    assert(drain_runtime_output(&session) == 1 && produced == APE_LINUX_CONSOLE_RING_SIZE);
    assert(drain_runtime_output(&session) == 1 && produced == 2 * APE_LINUX_CONSOLE_RING_SIZE);
    assert(tap_drains == 3 * APE_NET_QUEUE_SIZE);
    continuous_console = false;
    session.tap = NULL;
    irq_ready = false;
    assert(drain_runtime_output(&session) == 1 && delivered == 3);
    stopping = true;
    stop_error = -1;
    assert(stop_and_capture(&session, false) == -1 && order == 1);
    stop_error = 0;
    order = 0;
    bind_error = ENODATA;
    assert(stop_and_capture(&session, false) == 0 && order == 2);
    order = 0;
    assert(stop_and_capture(&session, true) == -1 && errno == EPROTO);
    order = 0;
    bind_error = EPROTO;
    assert(stop_and_capture(&session, false) == -1 && order == 2);
    bind_error = 0;
    order = 0;
    assert(stop_and_capture(&session, false) == 0 && order == 3 && delivered == 3);
    order = 0;
    capture_error = 1;
    assert(stop_and_capture(&session, false) == -1 && order == 3);
    struct ape_image_policy images = { 0 };
    struct ape_generation generation = {
        .number = UINT32_MAX, .lifecycle_ready = true, .console_established = true
    };
    order = 0;
    stop_error = -1;
    assert(restart_generation(&session, &images, &generation) == -1);
    assert(order == 1 && !final_observations && generation.number == UINT32_MAX);
    order = 0;
    stop_error = 0;
    assert(restart_generation(&session, &images, &generation) == -1);
    assert(final_observations == 1);
    assert(order == 3 && generation.number == UINT32_MAX && generation.lifecycle_ready);
    memset(map, 0x5a, sizeof(map));
    capture_error = 0;
    stop_error = 1;
    order = 0;
    assert(restart_generation(&session, &images, &generation) == 0);
    assert(order == 6 && generation.number == 1 && !generation.console_established);
    assert(!generation.lifecycle_ready && generation.control_attached);
    /* The simulated next boot never publishes a monitor record. */
    assert(old_publications_absent(map));
    order = 0;
    generation.number = UINT32_MAX;
    flush_error = -1;
    assert(restart_generation(&session, &images, &generation) == -1 && order == 3);
    assert(generation.number == UINT32_MAX);
    flush_error = 0;
    order = 0;
    prep_error = -1;
    assert(restart_generation(&session, &images, &generation) == -1 && order == 5);
    assert(!wait_for_start_gate(NULL));
    assert(!wait_for_start_gate("ready"));
    gate_error = EACCES;
    assert(wait_for_start_gate("inaccessible") == -1 && errno == EACCES);
    gate_error = ENOENT;
    console_stop = 1;
    assert(wait_for_start_gate("cancelled") == -1 && errno == EINTR);
    assert(!sleeps);
    console_stop = 0;
    assert(wait_for_start_gate("missing") == -1 && errno == ETIMEDOUT);
    assert(sleeps == 1);
}
"""


def check_fairness_harness():
    import importlib.util
    from contextlib import ExitStack
    from unittest.mock import Mock, patch

    spec = importlib.util.spec_from_file_location(
        "fairness", str(ROOT / "tests/ape-runtime-fairness-test.py"))
    fairness = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fairness)
    child = Mock()
    child.poll.return_value = None
    child.wait.side_effect = [subprocess.TimeoutExpired("iperf", 4), 0]
    stopped = Mock()
    with TemporaryDirectory() as directory:
        with patch.object(fairness.sp, "Popen", side_effect=[child, OSError("second client")]) as spawn:
            try:
                with ExitStack() as cleanup:
                    cleanup.callback(stopped)
                    fairness.traffic(cleanup, Path(directory), "trial", 10)
            except OSError as error:
                assert str(error) == "second client"
            else:
                raise AssertionError("partial spawn failure was lost")
            assert all(call[1]["stdout"].closed for call in spawn.call_args_list)
    child.terminate.assert_called_once()
    child.kill.assert_called_once()
    stopped.assert_called_once()

    # Even a child that fails both reap waits must not prevent service stop.
    child.wait.side_effect = subprocess.TimeoutExpired("iperf", 4)
    stopped.reset_mock()
    try:
        with ExitStack() as cleanup:
            cleanup.callback(stopped)
            cleanup.callback(fairness.reap, child)
    except subprocess.TimeoutExpired:
        pass
    stopped.assert_called_once()

    # Report cleanup failure without replacing a primary test failure.
    import contextlib
    import io
    stderr = io.StringIO()
    try:
        with contextlib.redirect_stderr(stderr), fairness.cleanup_scope() as cleanup:
            cleanup.callback(Mock(side_effect=OSError("cleanup error")))
            raise RuntimeError("primary failure")
    except RuntimeError as error:
        assert str(error) == "primary failure"
    assert "cleanup error" in stderr.getvalue()

    # Startup failure still stops the service and captures available logs.
    # A copy failure cannot replace the original startup exception.
    import os
    import shutil
    with TemporaryDirectory() as directory:
        root = Path(directory)
        runtime = root / "run"
        runtime.mkdir()
        real_copy = shutil.copyfileobj
        read_text = Path.read_text

        def copy_with_failure(source, target):
            if source.name.endswith("ape-console.log"):
                raise OSError("console copy failed")
            return real_copy(source, target)

        def start_failure(command, **kwargs):
            if "start" in command:
                (runtime / "ape-linux-service.log").write_text("startup log")
                (runtime / "ape-console.log").write_text("console log")
                raise OSError("startup failed")
            return Mock(returncode=1)

        def fake_modules(path, *args, **kwargs):
            if path == Path("/proc/modules"):
                return ""
            return read_text(path, *args, **kwargs)

        output = root / "evidence"
        errors = io.StringIO()
        with patch.object(fairness, "root", root), patch.object(fairness, "MANAGED_LOG_DIR", runtime), \
             patch.object(fairness.os, "geteuid", return_value=1000), \
             patch.dict(os.environ, {"TUXONAPE_VERIFY_CASE_DIAGNOSTICS": str(output)}), \
             patch.object(Path, "read_text", fake_modules), \
             patch.object(fairness.sp, "run", side_effect=start_failure) as run, \
             patch.object(shutil, "copyfileobj", side_effect=copy_with_failure), \
             contextlib.redirect_stderr(errors):
            try:
                fairness.main()
            except OSError as error:
                assert str(error) == "startup failed"
            else:
                raise AssertionError("startup failure was lost")
        assert run.call_args_list[-1][0][0][-1] == "stop"
        assert (output / "service.log").read_text() == "startup log"
        assert '"event": "stop-complete"' in (output / "observations.jsonl").read_text()
        assert "console copy failed" in errors.getvalue()

    # Cancellation during child creation is delivered after registration.
    import signal
    cancelled = fairness.Cancellation()
    child = Mock()
    child.poll.return_value = None
    stopped.reset_mock()

    def cancel_during_spawn(*args, **kwargs):
        cancelled.handle(signal.SIGTERM, None)
        return child

    with TemporaryDirectory() as directory:
        with patch.object(fairness.sp, "Popen", side_effect=cancel_during_spawn):
            try:
                with fairness.cleanup_scope(cancelled) as cleanup:
                    cleanup.callback(stopped)
                    fairness.traffic(cleanup, Path(directory), "cancelled", 10, cancelled)
            except SystemExit as error:
                assert error.code == 128 + signal.SIGTERM
            else:
                raise AssertionError("deferred SIGTERM did not cancel the run")
    child.terminate.assert_called_once()
    stopped.assert_called_once()

    cancelled = fairness.Cancellation()
    stopped.reset_mock()
    try:
        with fairness.cleanup_scope(cancelled) as cleanup:
            cleanup.callback(stopped)
            cancelled.handle(signal.SIGHUP, None)
    except SystemExit as error:
        assert error.code == 128 + signal.SIGHUP
    else:
        raise AssertionError("active case did not cancel")
    stopped.assert_called_once()

    result = {"start": {"timestamp": {"timesecs": 100}},
              "intervals": [{"sum": {"start": i, "end": i + 1, "bytes": 1}}
                            for i in range(5)]}
    import json
    with TemporaryDirectory() as directory:
        path = Path(directory) / "iperf.json"
        for invalid in ("", "{", json.dumps(dict(result, intervals=[]))):
            path.write_text(invalid)
            try:
                fairness.read_iperf(path)
            except RuntimeError as error:
                assert "No usable iperf interval evidence" in str(error)
            else:
                raise AssertionError("missing or malformed evidence was accepted")
        result["error"] = "interrupted"
        path.write_text(json.dumps(result))
        assert fairness.read_iperf(path)["error"] == "interrupted"
    fairness.require_overlap(result, [(102.5, 103.5)], "host sender")
    result["intervals"][2]["sum"]["bytes"] = 0
    try:
        fairness.require_overlap(result, [(102.5, 103.5)], "host receiver")
    except RuntimeError as error:
        assert "host receiver" in str(error)
    else:
        raise AssertionError("idle iperf interval passed the overlap oracle")


def check_final_crash_observation(source):
    final_capture = function(source, "final_crash_observation")
    fixture = r"""
#include <assert.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "ape_crash_host.h"
#include "ape_crash_log.h"

struct ape_session { struct ape_crash_snapshot *crash_snapshot; };
struct ape_generation { struct ape_crash_host crash; };

static void final_crash_observation(struct ape_session *session,
                                    struct ape_generation *generation,
                                    const char *path) {
""" + final_capture + r"""
}

int main(int argc, char **argv)
{
    size_t size = APE_CRASH_OFFSET + APE_CRASH_REGION_SIZE;
    void *mapping = calloc(1, size);
    struct ape_crash_shared *shared = (void *)((char *)mapping + APE_CRASH_OFFSET);
    struct ape_generation generation = {0};
    struct ape_session session = {.crash_snapshot = calloc(1, sizeof(*session.crash_snapshot))};

    assert(argc == 2 && mapping && session.crash_snapshot);
    assert(!ape_crash_host_initialize(mapping, size, 1));
    assert(!ape_crash_host_attach(&generation.crash, mapping, size));
    shared->type = APE_CRASH_TYPE_PANIC;
    shared->flags = APE_CRASH_FLAG_DESCRIPTION_VALID;
    const char message[] = "late committed panic";
    shared->description_length = sizeof(message) - 1;
    memcpy((char *)shared + APE_CRASH_DESCRIPTION_OFFSET, message, sizeof(message) - 1);
    __atomic_store_n(&shared->sequence, 2, __ATOMIC_RELEASE);
    final_crash_observation(&session, &generation, argv[1]);
    assert(generation.crash.last_sequence == 2);
    final_crash_observation(&session, &generation, argv[1]);

    /* After STOP no writer can finish this publication. */
    shared->description_length = sizeof("partial panic") - 1;
    memcpy((char *)shared + APE_CRASH_DESCRIPTION_OFFSET,
           "partial panic", shared->description_length);
    __atomic_store_n(&shared->sequence, 3, __ATOMIC_RELEASE);
    final_crash_observation(&session, &generation, argv[1]);
    assert(generation.crash.last_sequence == 2);
    free(session.crash_snapshot);
    free(mapping);
}
"""
    with TemporaryDirectory() as directory:
        path = Path(directory) / "final_crash.c"
        binary = path.with_suffix("")
        log = path.with_suffix(".log")
        path.write_text(fixture)
        host = ROOT / "host/tools"
        subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-Wall", "-Wextra",
                        "-Werror", "-I", str(ROOT / "include"), "-I", str(host),
                        str(path), str(host / "ape_crash.c"), str(host / "ape_crash_log.c"),
                        "-o", str(binary)], check=True)
        result = subprocess.run([str(binary), str(log)], check=True, stderr=subprocess.PIPE,
                                universal_newlines=True)
        contents = log.read_text()
        assert contents.count("late committed panic") == 1
        assert "partial panic" not in contents
        assert "APE crash publication interrupted by reset" in result.stderr


def check_session_signal_policy(source):
    prelude = """#define _POSIX_C_SOURCE 200809L
#include <assert.h>
#include <signal.h>
#include <stdbool.h>
#include <stddef.h>
static volatile sig_atomic_t console_stop, console_reset;
"""
    handlers = "".join(
        f"static void {name}(int signal_number) {{"
        + function(source, name) + "}\n"
        for name in ("console_signal", "console_reset_signal")
    )
    install = ("static int install_session_signals(bool linux_session) {"
               + function(source, "install_session_signals") + "}\n")
    scenario = """
int main(void)
{
    assert(install_session_signals(false) == 0);
    assert(raise(SIGUSR1) == 0 && !console_reset && !console_stop);
    assert(raise(SIGTERM) == 0 && console_stop);
    console_stop = 0;
    assert(install_session_signals(true) == 0);
    assert(raise(SIGUSR1) == 0 && console_reset && !console_stop);
    assert(raise(SIGHUP) == 0 && console_stop);
    return 0;
}
"""
    with TemporaryDirectory() as directory:
        path = Path(directory) / "signals.c"
        path.write_text(prelude + handlers + install + scenario)
        binary = path.with_suffix("")
        subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-Wall",
                        "-Wextra", "-Werror", str(path), "-o", str(binary)], check=True)
        subprocess.run([str(binary)], check=True)


def check_bounded_log():
    import importlib.util
    import io

    spec = importlib.util.spec_from_file_location(
        "bounded_log", str(ROOT / "scripts/lib/bounded-log.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    with TemporaryDirectory() as directory:
        path = Path(directory) / "capture"
        module.capture(str(path), 8, io.BufferedReader(io.BytesIO(b"0123456789abcdefghijk")))
        assert path.read_bytes() == b"ghijk"
        assert path.with_suffix(".1").read_bytes() == b"89abcdef"
        target = Path(directory) / "target"
        target.write_bytes(b"keep")
        path.unlink()
        path.symlink_to(target)
        data = io.BufferedReader(io.BytesIO(b"x" * 100000))
        module.capture(str(path), 8, data)
        assert not data.read() and target.read_bytes() == b"keep"


def check_log_writer_ownership():
    runtime = str(ROOT / "scripts/lib/ape-linux-runtime.sh")
    writer = str(ROOT / "scripts/lib/bounded-log.py")
    with TemporaryDirectory() as directory:
        root = Path(directory)
        lock = str(root / "lock")
        command = r"""
set -eu
. "$1"
exec 3>"$3/lock"
flock -n 3
exec 9>"$3/service-lock"
flock -n 9
open_log_stream "$3/capture" "$3" "$2"
if [ "$4" = normal ]; then
    printf 'finished' >&8
    exec 8>&-
    drain_log_stream "$log_stream_pid"
else
    (
        while [ ! -f "$3/release" ]; do sleep 0.02; done
        printf 'retired' >&8
    ) 3>&- 9>&- &
    : > "$3/ready"
    wait
fi
"""
        args = ["sh", "-c", command, "log-ownership", runtime, writer, directory]
        subprocess.run(args + ["normal"], check=True, timeout=10)
        assert (root / "capture").read_bytes() == b"finished"
        with subprocess.Popen(args + ["orphan"]) as supervisor:
            try:
                for _ in range(100):
                    if (root / "ready").exists():
                        break
                    time.sleep(0.02)
                assert (root / "ready").exists()
                supervisor.kill()
                supervisor.wait(timeout=5)
                blocked = subprocess.run(["flock", "-n", lock, "true"], timeout=5)
                assert blocked.returncode == 1
                subprocess.run(["flock", "-n", str(root / "service-lock"), "true"],
                               check=True, timeout=5)
            finally:
                (root / "release").touch()
                if supervisor.poll() is None:
                    supervisor.kill()
                    supervisor.wait(timeout=5)
        subprocess.run(["flock", "-w", "5", lock, "true"], check=True, timeout=6)
        assert (root / "capture").read_bytes() == b"retired"


def main():
    check_bounded_log()
    check_log_writer_ownership()
    check_fairness_harness()
    source = (ROOT / "host/tools/ape_session.c").read_text()
    check_session_signal_policy(source)
    check_final_crash_observation(source)
    session = function(source, "ape_session_run")
    dispatch_start = session.index("action_result = drain_runtime_output(&session);")
    dispatch_end = session.index("pollfds[0].fd =", dispatch_start)
    failure_reason = next(line for line in session.splitlines()
                          if "const char *failure_reason =" in line)
    cleanup_start = session.index("\nout_link:", dispatch_end)
    # Execute the real failure branch and labeled teardown with the TAP and
    # device stubs above. Success here means runtime dispatch missed FAILED.
    failure = ("""
static int dispatch_until_failure(struct ape_session session)
{
    const struct ape_session_options policy = { 0 }, *options = &policy;
    struct ape_generation generation = { .number = 7 };
    int action_result, ret = EXIT_FAILURE;
""" + failure_reason + """
    bool reset_confirmed;
    uint32_t tap_kicks;
""" + session[dispatch_start:dispatch_end] + "return EXIT_SUCCESS;\n"
               + session[cleanup_start:].replace("\nout_stop:", "")
                                        .replace("\nout_backends:", "")
                                        .replace("\nout_device:", "") + "\n}\n")
    body = function(source, "drain_runtime_output")
    timeout = next(line for line in source.splitlines()
                   if line.startswith("#define APE_START_GATE_TIMEOUT_MS "))
    gate = ("static int wait_for_start_gate(const char *path) {"
            + function(source, "wait_for_start_gate") + "\n}\n")
    tap_source = (ROOT / "host/tools/ape_tap.c").read_text()
    tap = ("static int ape_tap_drain(struct ape_tap *tap, uint32_t *kick_events) {"
           + function(tap_source, "ape_tap_drain") + "\n}\n")
    stop = ("static int stop_and_capture(struct ape_session *session, bool established) {"
            + function(source, "stop_and_capture") + "\n}\n")
    restart = ("static int restart_generation(struct ape_session *session,"
               "const struct ape_image_policy *images, struct ape_generation *generation) {"
               + function(source, "restart_generation") + "\n}\n")
    discard = ("static int tap_discard_input(struct ape_tap *tap) {"
               + function(tap_source, "tap_discard_input") + "\n}\n")
    terminal_source = (ROOT / "host/tools/ape_terminal.c").read_text()
    capture = ("static int real_terminal_capture(struct ape_terminal *terminal, uint32_t *kick_events) {"
               + function(terminal_source, "ape_terminal_capture") + "\n}\n")
    monitor_source = (ROOT / "host/tools/ape_console.c").read_text()
    diagnostics = (
        "static bool ape_monitor_exception_valid(const volatile struct ape_linux_crash_record *record) {"
        + function(monitor_source, "ape_monitor_exception_valid") + "\n}\n"
        + "static bool ape_monitor_boot_rejected(const volatile struct ape_linux_boot_desc *descriptor) {"
        + function(monitor_source, "ape_monitor_boot_rejected") + "\n}\n"
        + "static void report_monitor_failure(void *mapping, uint64_t size) {"
        + function(source, "report_monitor_failure") + "\n}\n")
    invalidate = ("static void ape_monitor_invalidate(void *mapping, uint64_t size) {"
                  + function(monitor_source, "ape_monitor_invalidate") + "\n}\n")
    prepare = ("static int ape_linux_prepare_shared(void *mapping, uint64_t allocation_size,"
               "uint64_t iova_base, const struct ape_image_policy *images,"
               "struct ape_generation *generation) {"
               + function(source, "ape_linux_prepare_shared") + "\n}\n")
    with TemporaryDirectory() as directory:
        path = Path(directory) / "dispatch.c"
        binary = path.with_suffix("")
        path.write_text(PRELUDE + tap + discard + "#undef write\n#undef read\n" + capture + stop + invalidate + prepare + restart + diagnostics + "static int drain_runtime_output(struct ape_session *session) {"
                        + body + "\n}\n" + failure + GATE_PRELUDE + timeout + "\n" + gate + MAIN)
        subprocess.run([*shlex.split(os.environ.get("CC", "cc")), "-Wall", "-Wextra",
                        "-Werror", "-I", str(ROOT / "include/uapi"), str(path), "-o", str(binary)], check=True)
        result = subprocess.run([str(binary)], check=True, stderr=subprocess.PIPE,
                                universal_newlines=True)
        assert "monitor failure: early diagnostic details unavailable" in result.stderr
        assert "monitor reported Linux boot descriptor error" not in result.stderr
    print("Runtime output dispatch and startup gate paths: passed")


if __name__ == "__main__":
    main()
