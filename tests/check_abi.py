#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause

"""Verify that host ABI headers and guest-kernel patch definitions agree."""

import ast
import re
import sys
import subprocess
import tempfile
from pathlib import Path


ROOT = Path(__file__).resolve().parent.parent


def fail(message):
    print(f"ABI mismatch: {message}", file=sys.stderr)
    raise SystemExit(1)


def patched_files(paths=None):
    if paths is None:
        paths = (
            "include/linux/ape_net.h", "include/linux/ape_control.h",
            "include/linux/ape_services.h", "include/linux/ape_crash.h",
            "include/linux/ape_doorbell.h", "drivers/tty/hvc/hvc_ape.c",
            "drivers/soc/ape/ape-doorbell.c",
        )
    with tempfile.TemporaryDirectory() as directory:
        for patch in sorted((ROOT / "guest/kernel/patches").glob("*.patch")):
            subprocess.check_call(
                ["git", "apply"] + ["--include=" + path for path in paths]
                + [str(patch)], cwd=directory)
        return {path: (Path(directory) / path).read_text(encoding="utf-8")
                for path in paths}


def required_file(files, path):
    try:
        return files[path]
    except KeyError:
        fail(f"guest kernel patch series does not add {path}")


def defines(source):
    result = {}
    for line in source.replace("\\\n", " ").splitlines():
        match = re.match(r"\s*#define\s+(\w+)\s+(.+)$", line)
        if not match or "(" in match.group(1):
            continue
        expression = re.sub(r"/\*.*?\*/", "", match.group(2)).strip()
        result[match.group(1)] = expression
    return result


def integer(expression):
    expression = re.sub(r"\bBIT\((\d+)\)", r"(1 << \1)", expression)
    expression = re.sub(r"(?<=[0-9a-fA-F])[uUlL]+\b", "", expression)
    try:
        tree = ast.parse(expression, mode="eval")
    except SyntaxError as error:
        fail(f"cannot parse integer expression {expression!r}: {error}")

    allowed = (
        ast.Expression,
        ast.Num,
        ast.Constant,
        ast.BinOp,
        ast.LShift,
        ast.BitOr,
        ast.BitAnd,
        ast.Add,
        ast.Sub,
        ast.USub,
        ast.UnaryOp,
    )
    if any(not isinstance(node, allowed) for node in ast.walk(tree)):
        fail(f"unsupported integer expression {expression!r}")
    return eval(compile(tree, "<ABI expression>", "eval"), {"__builtins__": {}})


def macro_value(table, name, resolving=None):
    try:
        expression = table[name]
    except KeyError:
        fail(f"missing macro {name}")
    if resolving is None:
        resolving = set()
    if name in resolving:
        fail(f"recursive macro definition involving {name}")
    resolving = resolving | {name}
    for identifier in set(re.findall(r"\b[A-Z][A-Z0-9_]*\b", expression)):
        if identifier in table:
            value = macro_value(table, identifier, resolving)
            expression = re.sub(rf"\b{re.escape(identifier)}\b",
                                str(value), expression)
    return integer(expression)


def compare_macros(host, guest, names):
    for name in names:
        host_value = macro_value(host, name)
        guest_value = macro_value(guest, name)
        if host_value != guest_value:
            fail(f"{name}: host {host_value:#x}, guest {guest_value:#x}")


def raw_structure_body(source, name):
    match = re.search(rf"struct\s+{re.escape(name)}\s*\{{(.*?)\n\}};", source,
                      re.DOTALL)
    if not match:
        fail(f"missing struct {name}")
    return match.group(1)


def structure_body(source, name):
    return re.sub(r"/\*.*?\*/", "", raw_structure_body(source, name),
                  flags=re.DOTALL)


def normalized_fields(source, name):
    fields = []
    for line in structure_body(source, name).splitlines():
        line = line.strip()
        if not line:
            continue
        line = re.sub(r"\b__u32\b", "u32", line)
        line = re.sub(r"\s+", " ", line)
        fields.append(line)
    return fields


def normalized_enum(source, name):
    match = re.search(rf"enum\s+{re.escape(name)}\s*\{{(.*?)\n\}};", source,
                      re.DOTALL)
    if not match:
        fail(f"missing enum {name}")
    body = re.sub(r"/\*.*?\*/", "", match.group(1), flags=re.DOTALL)
    return [re.sub(r"\s+", " ", line.strip())
            for line in body.splitlines() if line.strip()]


def require_type_doc(source, kind, name):
    """Require a Doxygen block immediately before a public ABI type."""
    pattern = rf"/\*\*(?:(?!\*/).)*\*/\s*{kind}\s+{re.escape(name)}\s*\{{"
    if not re.search(pattern, source, re.DOTALL):
        fail(f"{kind} {name} lacks a Doxygen type description")


def require_struct_member_docs(source, name):
    """Require an inline Doxygen description for every public ABI member."""
    for line in raw_structure_body(source, name).splitlines():
        line = line.strip()
        if not line or line.startswith("/*"):
            continue
        if ";" in line and not re.search(r"/\*\*<\s*\S.*?\*/\s*$", line):
            fail(f"struct {name} has undocumented member: {line}")


def require_enum_value_docs(source, name):
    """Require an inline Doxygen description for every public enum value."""
    match = re.search(rf"enum\s+{re.escape(name)}\s*\{{(.*?)\n\}};", source,
                      re.DOTALL)
    if not match:
        fail(f"missing enum {name}")
    for line in match.group(1).splitlines():
        line = line.strip()
        if line and not re.search(r"/\*\*<\s*\S.*?\*/\s*$", line):
            fail(f"enum {name} has undocumented value: {line}")


def check_public_docs(source, structs=(), enums=()):
    """Validate type and member documentation for one public ABI header."""
    for name in structs:
        require_type_doc(source, "struct", name)
        require_struct_member_docs(source, name)
    for name in enums:
        require_type_doc(source, "enum", name)
        require_enum_value_docs(source, name)


def u32_layout(source, name):
    offsets = {}
    offset = 0
    for line in structure_body(source, name).splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"__u32\s+(\w+)(?:\[(\d+)\])?\s*;", line)
        if not match:
            fail(f"unsupported field in struct {name}: {line}")
        count = int(match.group(2) or 1)
        offsets[match.group(1)] = offset
        offset += 4 * count
    return offsets, offset


def shared_layout():
    """Resolve the stock A9 layout from the monitor and public headers."""
    monitor = defines((ROOT / "guest/monitor/console.c").read_text())
    base = macro_value(monitor, "APE_RAM_BASE")
    linux = defines((ROOT / "include/uapi/ape_linux.h").read_text())
    offsets = {name: macro_value(linux, "APE_LINUX_" + name + "_OFFSET")
               for name in ("CONSOLE", "BOOT_DESC", "CRASH", "GUEST_RAM",
                            "KERNEL", "DTB")}
    regions = {"console": (offsets["CONSOLE"], 0x1000)}
    for name in ("control", "services", "crash", "net"):
        table = defines((ROOT / f"include/ape_{name}.h").read_text())
        prefix = "APE_" + name.upper()
        regions[name] = (macro_value(table, prefix + "_OFFSET"),
                         macro_value(table, prefix + "_REGION_SIZE"))
    return base, offsets, regions


def check_guest_layout():
    base, offsets, regions = shared_layout()
    header = (ROOT / "include/uapi/ape_linux.h").read_text()
    spans = list(regions.values())
    for key, struct in (("BOOT_DESC", "ape_linux_boot_desc"),
                        ("CRASH", "ape_linux_crash_record")):
        spans.append((offsets[key], u32_layout(header, struct)[1]))
    end = 0
    for offset, size in sorted(spans):
        if offset < end or size <= 0 or offset + size > offsets["GUEST_RAM"]:
            fail(f"overlapping or invalid shared region at {offset:#x}")
        end = offset + size
    dts = (ROOT / "guest/dtb/tegra210-ape.dts").read_text()

    def cells(node, prop):
        match = re.search(rf"\b{prop}\s*=\s*<([^>]+)>", node)
        if not match:
            fail(f"missing {prop} in {node}")
        return tuple(int(cell, 0) for cell in match[1].split())

    for name, (offset, size) in regions.items():
        node = re.search(rf'compatible\s*=\s*"tuxonape,ape-{name}";([^}}]*)', dts)
        if not node or cells(node[1], "reg") != (base + offset, size):
            fail(f"guest DTS {name}: expected {base + offset:#x}, size {size:#x}")
    memory = re.search(r'memory@\w+\s*\{([^}}]*)', dts)
    if not memory or cells(memory[1], "reg")[0] != base + offsets["GUEST_RAM"]:
        fail("guest DTS memory base disagrees with the reserved aperture")
    bell = re.search(r'compatible\s*=\s*"tuxonape,ape-doorbell";([^}}]*)', dts)
    if (not bell or not re.search(r"interrupt-parent\s*=\s*<&ape_agic>", bell[1])
            or cells(bell[1], "interrupts") != (0, 1, 4)):
        fail("guest doorbell must use level-high AGIC SPI 1")
    monitor = defines((ROOT / "guest/monitor/console.c").read_text())
    driver = defines((ROOT / "host/module/ape_linux_host.c").read_text())
    address, size = cells(bell[1], "reg")
    for index in (0, 1):
        register = f"AMISC_MAILBOX{index}"
        offset = macro_value(driver, "APE_" + register)
        if offset + 4 > size or address + offset != macro_value(monitor, register):
            fail(f"guest DTS and monitor disagree on {register}")


def main():
    check_guest_layout()
    host_net_source = (ROOT / "include/ape_net.h").read_text(encoding="utf-8")
    host_control_source = (ROOT / "include/ape_control.h").read_text(
        encoding="utf-8")
    host_services_source = (ROOT / "include/ape_services.h").read_text(
        encoding="utf-8")
    host_crash_source = (ROOT / "include/ape_crash.h").read_text(
        encoding="utf-8")
    host_linux_source = (ROOT / "include/uapi/ape_linux.h").read_text(
        encoding="utf-8")
    guest_files = patched_files()
    guest_net_source = required_file(guest_files, "include/linux/ape_net.h")
    guest_control_source = required_file(
        guest_files, "include/linux/ape_control.h")
    guest_services_source = required_file(
        guest_files, "include/linux/ape_services.h")
    guest_crash_source = required_file(
        guest_files, "include/linux/ape_crash.h")
    guest_hvc_source = required_file(guest_files, "drivers/tty/hvc/hvc_ape.c")
    guest_doorbell_source = required_file(
        guest_files, "drivers/soc/ape/ape-doorbell.c")
    guest_doorbell_header = required_file(
        guest_files, "include/linux/ape_doorbell.h")

    check_public_docs(host_linux_source, structs=(
        "ape_linux_console_shared", "ape_linux_boot_desc",
        "ape_linux_crash_record", "ape_linux_info", "ape_linux_reg_read",
        "ape_linux_alloc_ram", "ape_linux_boot", "ape_linux_eventfd",
        "ape_linux_event", "ape_linux_kick",
    ), enums=(
        "ape_linux_state", "ape_linux_feature", "ape_linux_clock",
        "ape_linux_event_type", "ape_linux_boot_state",
        "ape_linux_boot_error", "ape_linux_exception",
        "ape_linux_reg_block",
    ))
    check_public_docs(host_net_source, structs=(
        "ape_net_desc", "ape_net_index", "ape_net_status", "ape_net_shared",
    ))
    check_public_docs(host_control_source, structs=("ape_control_shared",),
                      enums=("ape_control_command", "ape_control_state"))
    check_public_docs(host_services_source,
                      structs=("ape_services_shared",))
    check_public_docs(host_crash_source, structs=("ape_crash_shared",),
                      enums=("ape_crash_type",))

    host_net = defines(host_net_source)
    guest_net = defines(guest_net_source)
    compare_macros(host_net, guest_net, (
        "APE_NET_MAGIC",
        "APE_NET_VERSION",
        "APE_NET_REGION_SIZE",
        "APE_NET_QUEUE_SIZE",
        "APE_NET_BUFFER_SIZE",
        "APE_NET_MTU",
        "APE_NET_MIN_FRAME_SIZE",
        "APE_NET_MAX_FRAME_SIZE",
        "APE_NET_TX_DESC_OFFSET",
        "APE_NET_RX_DESC_OFFSET",
        "APE_NET_TX_BUFFER_OFFSET",
        "APE_NET_RX_BUFFER_OFFSET",
        "APE_NET_FEATURE_FIXED_SLOTS",
        "APE_NET_STATUS_HOST_READY",
        "APE_NET_STATUS_GUEST_READY",
        "APE_NET_STATUS_LINK_UP",
        "APE_NET_STATUS_FAILED",
        "APE_NET_DESC_READY",
    ))
    for name in ("ape_net_desc", "ape_net_index", "ape_net_status",
                 "ape_net_shared"):
        host_fields = normalized_fields(host_net_source, name)
        guest_fields = normalized_fields(guest_net_source, name)
        if host_fields != guest_fields:
            fail(f"struct {name} fields differ:\n"
                 f"  host:  {host_fields}\n  guest: {guest_fields}")

    host_control = defines(host_control_source)
    guest_control = defines(guest_control_source)
    compare_macros(host_control, guest_control, (
        "APE_CONTROL_MAGIC",
        "APE_CONTROL_VERSION",
        "APE_CONTROL_REGION_SIZE",
        "APE_CONTROL_FEATURE_LIFECYCLE",
    ))
    control_host_fields = normalized_fields(
        host_control_source, "ape_control_shared")
    control_guest_fields = normalized_fields(
        guest_control_source, "ape_control_shared")
    if control_host_fields != control_guest_fields:
        fail("struct ape_control_shared fields differ:\n"
             f"  host:  {control_host_fields}\n"
             f"  guest: {control_guest_fields}")
    for name in ("ape_control_command", "ape_control_state"):
        host_values = normalized_enum(host_control_source, name)
        guest_values = normalized_enum(guest_control_source, name)
        if host_values != guest_values:
            fail(f"enum {name} differs:\n"
                 f"  host:  {host_values}\n  guest: {guest_values}")

    host_services = defines(host_services_source)
    guest_services = defines(guest_services_source)
    compare_macros(host_services, guest_services, (
        "APE_SERVICES_REGION_SIZE",
        "APE_SERVICES_MAGIC",
        "APE_SERVICES_VERSION",
        "APE_SERVICES_FEATURE_TIME",
        "APE_SERVICES_FEATURE_ENTROPY",
        "APE_SERVICES_ENTROPY_OFFSET",
        "APE_SERVICES_ENTROPY_SIZE",
    ))
    services_host_fields = normalized_fields(
        host_services_source, "ape_services_shared")
    services_guest_fields = normalized_fields(
        guest_services_source, "ape_services_shared")
    if services_host_fields != services_guest_fields:
        fail("struct ape_services_shared fields differ:\n"
             f"  host:  {services_host_fields}\n"
             f"  guest: {services_guest_fields}")

    host_crash = defines(host_crash_source)
    guest_crash = defines(guest_crash_source)
    compare_macros(host_crash, guest_crash, (
        "APE_CRASH_REGION_SIZE",
        "APE_CRASH_MAGIC",
        "APE_CRASH_VERSION",
        "APE_CRASH_FEATURE_KMSG",
        "APE_CRASH_FEATURE_REGISTERS",
        "APE_CRASH_DESCRIPTION_OFFSET",
        "APE_CRASH_DESCRIPTION_SIZE",
        "APE_CRASH_LOG_OFFSET",
        "APE_CRASH_LOG_SIZE",
        "APE_CRASH_FLAG_REGISTERS_VALID",
        "APE_CRASH_FLAG_LOG_VALID",
        "APE_CRASH_FLAG_LOG_TRUNCATED",
        "APE_CRASH_FLAG_DESCRIPTION_VALID",
        "APE_CRASH_FLAG_REGISTERS_FROM_OOPS",
    ))
    crash_host_fields = normalized_fields(
        host_crash_source, "ape_crash_shared")
    crash_guest_fields = normalized_fields(
        guest_crash_source, "ape_crash_shared")
    if crash_host_fields != crash_guest_fields:
        fail("struct ape_crash_shared fields differ:\n"
             f"  host:  {crash_host_fields}\n"
             f"  guest: {crash_guest_fields}")
    crash_host_values = normalized_enum(host_crash_source, "ape_crash_type")
    crash_guest_values = normalized_enum(guest_crash_source,
                                         "ape_crash_type")
    if crash_host_values != crash_guest_values:
        fail("enum ape_crash_type differs:\n"
             f"  host:  {crash_host_values}\n"
             f"  guest: {crash_guest_values}")

    host_linux = defines(host_linux_source)
    guest_hvc = defines(guest_hvc_source)
    console_macros = {
        "APE_CONSOLE_MAGIC": "APE_LINUX_CONSOLE_MAGIC",
        "APE_CONSOLE_VERSION": "APE_LINUX_CONSOLE_VERSION",
        "APE_CONSOLE_TX_OFFSET": "APE_LINUX_CONSOLE_TX_OFFSET",
        "APE_CONSOLE_RX_OFFSET": "APE_LINUX_CONSOLE_RX_OFFSET",
        "APE_CONSOLE_RING_SIZE": "APE_LINUX_CONSOLE_RING_SIZE",
        "APE_CONSOLE_FLAG_READY": "APE_LINUX_CONSOLE_FLAG_READY",
        "APE_CONSOLE_FLAG_IRQ_READY": "APE_LINUX_CONSOLE_FLAG_IRQ_READY",
    }
    for guest_name, host_name in console_macros.items():
        guest_value = macro_value(guest_hvc, guest_name)
        host_value = macro_value(host_linux, host_name)
        if guest_value != host_value:
            fail(f"{guest_name}/{host_name}: guest {guest_value:#x}, "
                 f"host {host_value:#x}")

    offsets, size = u32_layout(host_linux_source, "ape_linux_console_shared")
    expected_size = macro_value(host_linux, "APE_LINUX_CONSOLE_HEADER_SIZE")
    if size != expected_size:
        fail(f"console structure size {size}, header says {expected_size}")
    offset_macros = {
        "APE_MAGIC": "magic",
        "APE_VERSION": "version",
        "APE_HEADER_SIZE": "header_size",
        "APE_FLAGS": "flags",
        "APE_TX_OFFSET": "tx_offset",
        "APE_TX_SIZE": "tx_size",
        "APE_RX_OFFSET": "rx_offset",
        "APE_RX_SIZE": "rx_size",
        "APE_TX_PRODUCER": "tx_producer",
        "APE_TX_CONSUMER": "tx_consumer",
        "APE_RX_PRODUCER": "rx_producer",
        "APE_RX_DROPPED": "rx_dropped",
        "APE_RX_CONSUMER": "rx_consumer",
    }
    for guest_name, field in offset_macros.items():
        guest_value = macro_value(guest_hvc, guest_name)
        if guest_value != offsets[field]:
            fail(f"{guest_name}: guest {guest_value:#x}, "
                 f"host field {field} at {offsets[field]:#x}")

    doorbell = defines(guest_doorbell_header)
    doorbell_map = {
        "APE_DOORBELL_CONSOLE_RX": "APE_LINUX_MBOX_CONSOLE_RX",
        "APE_DOORBELL_CONSOLE_TX_SPACE": "APE_LINUX_MBOX_CONSOLE_TX_SPACE",
        "APE_DOORBELL_NET_TX": "APE_LINUX_MBOX_NET_TX",
        "APE_DOORBELL_NET_RX_SPACE": "APE_LINUX_MBOX_NET_RX_SPACE",
        "APE_DOORBELL_NET_STATE": "APE_LINUX_MBOX_NET_STATE",
        "APE_DOORBELL_CONTROL": "APE_LINUX_MBOX_CONTROL",
        "APE_DOORBELL_SERVICES": "APE_LINUX_MBOX_SERVICES",
        "APE_DOORBELL_CRASH": "APE_LINUX_MBOX_CRASH",
    }
    for guest_name, host_name in doorbell_map.items():
        guest_value = macro_value(doorbell, guest_name)
        host_value = macro_value(host_linux, host_name)
        if guest_value != host_value:
            fail(f"{guest_name}/{host_name}: guest {guest_value:#x}, "
                 f"host {host_value:#x}")
    driver = defines((ROOT / "host/module/ape_linux_host.c").read_text())
    compare_macros(driver, defines(guest_doorbell_source),
                   ("APE_AMISC_MAILBOX0", "APE_AMISC_MAILBOX1"))
    guest_valid = macro_value(defines(guest_doorbell_source),
                              "APE_DOORBELL_VALID")
    host_valid = macro_value(host_linux, "APE_LINUX_MBOX_VALID")
    if guest_valid != host_valid:
        fail(f"doorbell valid bit: guest {guest_valid:#x}, host {host_valid:#x}")

    print("ABI consistency: passed")


if __name__ == "__main__":
    main()
