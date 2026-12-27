#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check ordering landmarks in the host, monitor and patched guest sources."""

from itertools import permutations
import re

from check_abi import ROOT, patched_files


def function(source, name):
    match = re.search(rf"^\w[^\n]*\b{re.escape(name)}\([^;{{]*\)\s*\{{",
                      source, re.MULTILINE)
    if not match:
        raise AssertionError(f"missing function definition: {name}")
    return source[match.end():source.index("\n}", match.end())]


def ordered(body, *patterns):
    for pattern in patterns:
        match = re.search(pattern, body)
        if not match:
            return False
        body = body[match.end():]
    return True


FENCE = re.compile(r"(?:mb|wmb|rmb|barrier|__atomic_thread_fence)\(")


def check_fence_path(body, fence, following):
    """Reject a conditional fence that guards less code than its next access."""
    prefix = body[:fence]
    statement = re.split(r"[;{}]", prefix)[-1]
    if statement.strip():
        raise AssertionError("ordering fence is not a standalone statement")
    for target in re.findall(r"\bgoto\s+(\w+)\s*;", prefix):
        label = r"(?m)^\s*" + re.escape(target) + r"\s*:"
        if re.search(label, body[fence:following]):
            raise AssertionError("jump can bypass ordering fence")
    scopes = []
    # Ignore semicolons in a for header when identifying its body.
    structure = re.sub(r"\bfor\s*\([^{}]*?\)\s*(?=\{)",
                       lambda m: m.group().replace(";", " "), prefix)
    for token in re.finditer(r"[{};]", structure):
        if token.group() == "{":
            preceding = re.split(r"[;{}]", structure[:token.start()])[-1]
            branch = re.search(r"\b(if|else|switch|while|for|do)\b", preceding)
            scopes.append((token.start(), branch.group() if branch else None))
        elif token.group() == "}" and scopes:
            scopes.pop()
    for opening, scope in scopes:
        if not scope:
            continue
        depth = 1
        for token in re.finditer(r"[{}]", body[opening + 1:following]):
            depth += 1 if token.group() == "{" else -1
            if depth == 0:
                if scope != "do" or re.search(r"\b(break|continue)\s*;", body[opening:fence]):
                    raise AssertionError("ordering fence can be skipped before publication")
                break


def check_loop_paths():
    invalid = (
        "while (count > 4096) { wmb(); break; } publish();",
        "for (i = 0; i < count; i++) { wmb(); } publish();",
        "do { if (skip) break; wmb(); } while (0); publish();",
        "do { if (skip) continue; wmb(); } while (0); publish();",
    )
    for sample in invalid:
        try:
            check_fence_path(sample, sample.index("wmb"), sample.index("publish"))
        except AssertionError:
            continue
        raise AssertionError(f"accepted fence bypass in {sample}")
    for sample in (
        "while (count) { wmb(); publish(); }",
        "if (!valid) return; wmb(); publish();",
        "do { wmb(); } while (0); publish();",
    ):
        check_fence_path(sample, sample.index("wmb"), sample.index("publish"))


def check(source, name, *patterns):
    body = function(re.sub(r"/\*.*?\*/|//[^\n]*", "", source, flags=re.S), name)
    if not ordered(body, *patterns):
        raise AssertionError(f"{name}: missing or misordered landmarks {patterns}")
    # Remove each matched ordering operation independently. Other barriers
    # in the same function must not mask removal of the required operation.
    cursor = 0
    for index, pattern in enumerate(patterns):
        match = re.compile(pattern).search(body, cursor)
        cursor = match.end()
        if re.search(r"wmb|rmb|barrier|__ATOMIC_|__atomic_thread_fence", pattern):
            weakened = body[:match.start()] + body[match.end():]
            if ordered(weakened, *patterns):
                raise AssertionError(f"{name}: check accepted missing {pattern}")

            # Keep the surrounding access intact while weakening the primitive.
            replacement = re.sub(r"__ATOMIC_(ACQUIRE|RELEASE)", "__ATOMIC_RELAXED",
                                 match.group())
            replacement = re.sub(r"\b(wmb|rmb|barrier)\(\)", "(void)0", replacement)
            if replacement == match.group() or ordered(
                    body[:match.start()] + replacement + body[cursor:], *patterns):
                raise AssertionError(f"{name}: ineffective weakening of {pattern}")

            # A fence after the protected access is too late, even when
            # the function still contains the same number of fences.
            if index + 1 < len(patterns) and FENCE.match(match.group()):
                following = re.compile(patterns[index + 1]).search(body, cursor)
                check_fence_path(body, match.start(), following.start())
                for guard in ("if (0) ", "if (count > 4096) ", "if (0) { "):
                    changed = body[:match.start()] + guard + body[match.start():]
                    shifted = following.start() + len(guard)
                    if guard.endswith("{ "):
                        closing = changed.index(";", cursor + len(guard)) + 1
                        changed = changed[:closing] + " }" + changed[closing:]
                        shifted += 2
                    try:
                        check_fence_path(changed, match.start() + len(guard), shifted)
                    except AssertionError:
                        pass
                    else:
                        raise AssertionError(f"{name}: accepted conditional {pattern}")
                end = body.index(";", following.start()) + 1
                fence_end = body.index(";", cursor) + 1
                moved = (body[:match.start()] + body[fence_end:end]
                         + body[match.start():fence_end] + body[end:])
                if ordered(moved, *patterns):
                    raise AssertionError(f"{name}: check accepted late {pattern}")


def check_model(events, edges, forbidden):
    """Enumerate visibility orders in a partial-order model."""
    def admits_bad_order(required):
        for order in permutations(events):
            position = {event: index for index, event in enumerate(order)}
            if all(position[a] < position[b] for a, b in required) and forbidden(position):
                return True
        return False

    if admits_bad_order(edges):
        raise AssertionError(f"required edges allow a forbidden outcome: {edges}")
    for edge in edges:
        if not admits_bad_order([item for item in edges if item != edge]):
            raise AssertionError(f"edge removal did not expose a forbidden outcome: {edge}")


def main():
    check_loop_paths()
    guest_paths = (
        "drivers/tty/hvc/hvc_ape.c",
        "drivers/net/ethernet/ape/ape-net.c",
        "drivers/soc/ape/ape-control.c",
        "drivers/soc/ape/ape-services.c",
        "drivers/soc/ape/ape-crash.c",
        "drivers/soc/ape/ape-doorbell.c",
    )
    console, net, control, services, crash, bell = patched_files(guest_paths).values()
    host = ROOT / "host/tools"

    check(console, "ape_ring_put", r"writeb_relaxed", r"wmb\(\)", r"writel_relaxed.*APE_RX_PRODUCER")
    check(console, "ape_ring_get", r"readl_relaxed.*APE_TX_PRODUCER", r"rmb\(\)",
          r"readb_relaxed", r"\bmb\(\)", r"writel_relaxed.*APE_TX_CONSUMER")
    check(net, "ape_net_start_xmit", r"memcpy_toio", r"wmb\(\)", r"writel.*tx_producer.value")
    check(net, "ape_net_poll", r"readl.*rx_producer.value", r"rmb\(\)",
          r"memcpy_fromio", r"\bmb\(\)", r"writel.*rx_consumer.value")
    check(control, "ape_control_process_request", r"smp_load_acquire.*control->ready",
          r"readl.*shared->sequence", r"rmb\(\)", r"readl.*shared->command")
    check(control, "ape_control_probe", r"devm_register_sys_off_handler.*SYS_OFF_MODE_RESTART",
          r"ape_control_publish.*APE_CONTROL_STATE_READY", r"smp_store_release.*control->ready",
          r"schedule_work")
    check(control, "ape_control_publish", r"writel.*event_sequence", r"wmb\(\)", r"writel.*shared->error", r"wmb\(\)", r"writel.*event_sequence", r"ape_doorbell_ring\(")
    check(services, "ape_services_read_time", r"before = readl", r"rmb\(\)",
          r"readl.*realtime_nanoseconds", r"rmb\(\)", r"after = readl")
    check(services, "ape_services_hwrng_read", r"readl.*entropy_producer", r"readb\(",
          r"\bmb\(\)", r"writel.*entropy_consumer")
    check(crash, "ape_crash_dump", r"writel\(sequence \+ 1", r"memcpy_toio",
          r"wmb\(\)", r"writel\(sequence \+ 2")
    check(bell, "ape_doorbell_ring", r"wmb\(\)", r"writel\(")
    check(bell, "ape_doorbell_interrupt", r"writel\(0", r"readl.*MAILBOX1", r"atomic_notifier_call_chain")

    console = (host / "ape_console.c").read_text()
    check(console, "ape_console_host_write", r"tx_consumer, __ATOMIC_ACQUIRE",
          r"ring\[.*= buffer", r"tx_producer,[^;]*__ATOMIC_RELEASE")
    check(console, "ape_console_host_read", r"rx_producer, __ATOMIC_ACQUIRE",
          r"buffer\[.*= ring", r"rx_consumer,[^;]*__ATOMIC_RELEASE")
    check(console, "ape_monitor_exception_valid",
          r"record->magic, __ATOMIC_ACQUIRE", r"record->version", r"record->exception")
    check(console, "ape_monitor_boot_rejected",
          r"descriptor->state, __ATOMIC_ACQUIRE", r"descriptor->magic",
          r"descriptor->version", r"descriptor->header_size", r"descriptor->error")
    net = (host / "ape_net.c").read_text()
    check(net, "load_acquire", r"__ATOMIC_ACQUIRE")
    check(net, "store_release", r"__ATOMIC_RELEASE")
    check(net, "ape_net_host_read", r"load_acquire", r"memcpy\(frame", r"store_release")
    check(net, "ape_net_host_write", r"load_acquire", r"memcpy\(", r"store_release")
    control = (host / "ape_control.c").read_text()
    check(control, "ape_control_host_request", r"shared->command,", r"shared->sequence,[^;]*__ATOMIC_RELEASE")
    check(control, "ape_control_host_snapshot", r"before = [^;]*__ATOMIC_ACQUIRE",
          r"snapshot->state", r"__atomic_thread_fence\(__ATOMIC_ACQUIRE\)",
          r"after = __atomic_load_n")
    services = (host / "ape_services.c").read_text()
    check(services, "ape_services_host_update_time", r"time_sequence, sequence \+ 1",
          r"__atomic_thread_fence\(__ATOMIC_RELEASE\)", r"realtime_seconds_low =",
          r"time_sequence, sequence \+ 2,[^;]*__ATOMIC_RELEASE")
    check(services, "ape_services_host_refill_entropy", r"entropy_consumer,[^;]*__ATOMIC_ACQUIRE",
          r"services->entropy\[", r"entropy_producer, producer,[^;]*__ATOMIC_RELEASE")
    check((host / "ape_crash.c").read_text(), "ape_crash_host_snapshot",
          r"before = [^;]*__ATOMIC_ACQUIRE", r"memcpy", r"__atomic_thread_fence\(__ATOMIC_ACQUIRE\)",
          r"after = [^;]*__ATOMIC_ACQUIRE")
    monitor = (ROOT / "guest/monitor/console.c").read_text()
    check(monitor, "console_init", r'rx_write\(', r"barrier\(\)",
          r"console->flags = APE_LINUX_CONSOLE_FLAG_READY", r"ring_host\(")
    check(monitor, "boot_error", r"boot_desc->error = error", r"barrier\(\)",
          r"boot_desc->state = APE_LINUX_BOOT_ERROR", r"barrier\(\)",
          r"ring_host\(APE_LINUX_MBOX_MONITOR_CRASH\)")
    check(monitor, "monitor_exception", r"crash_record->magic = 0",
          r"crash_record->exception = exception", r"crash_record->reserved\[i\] = 0",
          r"barrier\(\)", r"crash_record->magic = APE_LINUX_CRASH_MAGIC",
          r"barrier\(\)", r"ring_host\(APE_LINUX_MBOX_MONITOR_CRASH\)")
    if re.search(r"\b(?:boot_desc|boot_error)\b", function(monitor, "monitor_exception")):
        raise AssertionError("monitor_exception: exception must leave the boot descriptor alone")
    check(monitor, "ring_host", r"barrier\(\)", r"\*mailbox0 =")
    check(monitor, "rx_put", r"ring\[.*= byte", r"barrier\(\)", r"rx_producer =")
    check(monitor, "consume_tx", r"producer = console->tx_producer",
          r"rx_put\(ring", r"barrier\(\)", r"tx_consumer =")
    check((ROOT / "host/module/ape_linux_host.c").read_text(), "ape_kick",
          r"readl.*MAILBOX1", r"wmb\(\)", r"writel\(")

    for chain in (
        ("payload visible", "producer visible", "producer observed", "payload read"),
        ("payload read", "consumer visible", "consumer observed", "slot overwritten"),
        ("payload visible", "marker visible", "doorbell observed", "state read"),
    ):
        check_model(chain, list(zip(chain, chain[1:])),
                    lambda pos: pos[chain[0]] > pos[chain[-1]])
    # One writer update and one reader attempt. Each payload field can
    # become visible independently between the odd and even markers.
    snapshot_events = ("odd", "x", "y", "even", "before", "read x", "read y", "after")
    snapshot_edges = [("odd", "x"), ("odd", "y"), ("x", "even"), ("y", "even"),
                      ("before", "read x"), ("before", "read y"),
                      ("read x", "after"), ("read y", "after")]

    def accepts_mixed_snapshot(pos):
        def sequence(sample):
            if pos["even"] < pos[sample]:
                return 2
            return int(pos["odd"] < pos[sample])

        before = sequence("before")
        return (before != 1 and before == sequence("after")
                and (pos["x"] < pos["read x"]) != (pos["y"] < pos["read y"]))

    check_model(snapshot_events, snapshot_edges, accepts_mixed_snapshot)
    # Lifecycle uses the same snapshot ordering as RTC. An odd marker
    # defers observation without holding up other runtime channels.
    print("Shared-memory ordering landmarks and visibility models: passed")


if __name__ == "__main__":
    main()
