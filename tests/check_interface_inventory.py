#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check exposed operations against their designated contract documents."""

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
INTERNAL_LAUNCHER_COMMANDS = {
    # Privileged reentry and supervisor coordination.
    "_start", "_stop", "_restart", "_reboot", "_serve", "_service-running",
}


def read(path):
    return (ROOT / path).read_text()


def inventory(pattern, source, label):
    entries = set(re.findall(pattern, source, re.MULTILINE))
    if not entries:
        raise ValueError(f"{label}: no entries found; check the source format")
    return entries


def documented_options(document):
    entries = set()
    for row in document.splitlines():
        if not row.startswith("| `-"):
            continue
        _, option_cell, command_cell, contract, *_ = row.split("|")
        if not contract.strip():
            raise ValueError(f"option without caller contract: {option_cell}")
        # A command synopsis, such as a table row for `boot-linux`, starts
        # with the command name and is therefore excluded.
        for option in re.findall(r"`(-[\w-]+)(?: [^`]*)?`", option_cell):
            for command in re.findall(r"`([\w-]+)`", command_cell):
                entries.add((command, option))
    return entries


def option_invocations(launcher, worker):
    shell_options = set()
    for command, parser in (("start", "parse_start"), ("log", "show_log")):
        body = launcher.split(parser + "()\n{", 1)[1].split("\n}", 1)[0]
        for branch in re.findall(r"^\s*(-[\w|-]+)\)", body, re.M):
            shell_options.update((command, option) for option in branch.split("|") if option != "--")

    names = re.findall(r'\{ "([\w-]+)", (?:required|optional|no)_argument,', worker)
    flags = re.findall(r"^\s*(APE_OPTION_\w+),$", worker.split(
        "option_flags[] = {", 1)[1].split("};", 1)[0], re.M)
    if len(names) != len(flags) or len(flags) != len(set(flags)):
        raise ValueError("apectl option flags do not correspond to options")
    worker_options = set()
    for command, entry in re.findall(r'\{ "([\w-]+)", (command_\w+) \}', worker):
        body = worker.split("static int " + entry + "(int argc, char **argv)\n{", 1)[1].split("\n}", 1)[0]
        call = re.search(r"parse_command_arguments\(argc, argv, ([^,]+),", body)
        if not call:
            continue
        allowed = call[1]
        if allowed == "allowed":
            allowed = re.search(r"const unsigned int allowed = ([^;]+);", body)[1]
        for flag in re.findall(r"APE_OPTION_\w+", allowed):
            worker_options.add((command, "--" + names[flags.index(flag)]))
    return shell_options, worker_options


def validate():
    driver = read("host/module/ape_linux_host.c")
    kmd = read("docs/architecture/ape-kmd.md")
    launcher = read("scripts/ape-linux")
    launcher_doc = read("docs/implementation/ape-linux.md")
    worker = read("host/tools/apectl.c")
    worker_doc = read("docs/implementation/diagnostics.md")
    ioctls = inventory(r"^#define APE_LINUX_IOC_(\w+)\s+(?:\\\s*)?_IO\w*\(",
                       read("include/uapi/ape_linux.h"), "UAPI ioctls")
    dispatched = inventory(r"^\s*case APE_LINUX_IOC_(\w+):", driver, "ioctl dispatch")
    parameters = inventory(r"^\s*module_param\(\s*(\w+)\s*,", driver, "module parameters")

    commands = set()
    dispatch = launcher.split('case "${1:-}" in\n')[-1]
    for branch in inventory(r"^([\w|-]+)\)$", dispatch, "launcher dispatch"):
        commands.update(branch.split("|"))
    options = set()
    for branch in inventory(r"^\s*(-[\w|-]+)\)", launcher, "launcher options"):
        options.update(branch.split("|"))
    worker_commands = inventory(r'\{ "([\w-]+)", command_\w+ \}', worker, "worker commands")
    worker_options = inventory(r'\{ "([\w-]+)", (?:required|optional|no)_argument,',
                               worker, "worker options")

    errors = []

    def require(label, expected, covered):
        for name in sorted(expected - covered):
            errors.append(f"{label}: missing {name}")

    require("ioctl dispatch", ioctls, dispatched)
    require("ioctl UAPI", dispatched, ioctls)
    require("KMD ioctl contract rows", ioctls, set(re.findall(r"^\| \[`(\w+)`\]", kmd, re.M)))
    require("KMD parameter contract rows", parameters,
            set(re.findall(r"^\| `(\w+)` \|", kmd, re.M)))
    parameter_defaults = dict(re.findall(
        r"^\| `(\w+)` \| `(\w+)`(?: MiB)? \| .+ \|$", kmd, re.M))
    for parameter in sorted(parameters):
        declaration = re.search(
            r"^static (bool|unsigned int|unsigned long) " + parameter + r"(?: = (\w+))?;$",
            driver, re.M)
        if not declaration:
            errors.append(f"KMD default declaration missing for {parameter}")
            continue
        token = declaration[2] or ("false" if declaration[1] == "bool" else "0")
        if token.startswith("APE_"):
            definition = re.search(r"^#define\s+" + token + r"\s+(\w+)$", driver, re.M)
            token = definition[1] if definition else token
        if re.fullmatch(r"(?:0x[0-9a-fA-F]+|[0-9]+)[UL]+", token):
            token = token.rstrip("UL")
        if parameter_defaults.get(parameter) != token:
            errors.append(f"KMD default {parameter} differs from its contract")
    require("launcher command contract rows", commands - INTERNAL_LAUNCHER_COMMANDS,
            set(re.findall(r"`([\w-]+)`", "\n".join(
                line.split("|")[1] for line in launcher_doc.splitlines() if line.startswith("|")))))
    require("launcher internal classification", INTERNAL_LAUNCHER_COMMANDS, commands)
    require("launcher option contract rows", options - {"--"},
            set(re.findall(r"`(-[\w-]+)`", "\n".join(
                line.split("|")[1] for line in launcher_doc.splitlines() if line.startswith("|")))))
    require("worker command contract rows", worker_commands,
            set(re.findall(r"^\| `([\w-]+)(?:`| )", worker_doc, re.M)))
    require("worker option contract rows", {"--" + option for option in worker_options},
            set(re.findall(r"^\| `(--[\w-]+)(?:`| )", worker_doc, re.M)))
    for name, actual, document in zip(("launcher", "worker"),
                                      option_invocations(launcher, worker),
                                      (launcher_doc, worker_doc)):
        documented = documented_options(document)
        for command, option in sorted(actual ^ documented):
            owner = "code" if (command, option) in actual else "documentation"
            errors.append(f"{name} invocation {command} {option}: only in {owner}")

    defaults = dict(re.findall(r"^(default_\w+)=([\w.-]+)$", launcher, re.M))
    documented_defaults = dict(re.findall(r"^\| `(default_\w+)` \| `([\w.-]+)` \| .+ \|$",
                                          launcher_doc, re.M))
    for setting in sorted(defaults.keys() | documented_defaults.keys()):
        if defaults.get(setting) != documented_defaults.get(setting):
            errors.append(f"launcher default {setting} differs from its contract")
    service_architecture = read("docs/architecture/ape-service.md")
    shell_status = read("scripts/lib/ape-linux-runtime.sh")
    accepted_states = re.search(r"state !~ /\^\(([^)]+)\)\$/", shell_status)
    if not accepted_states:
        raise ValueError("worker state acceptance check missing")
    states = set(accepted_states[1].split("|"))
    diagram_states = set(re.findall(r'^\s+state "([\w-]+)" as \w+', service_architecture, re.M))
    published_states = inventory(r'\[APE_SESSION_\w+] = "([\w-]+)"',
                                 read("host/tools/ape_session.c"), "worker status names")
    for state in sorted(states | diagram_states | published_states):
        if not (state in states and state in diagram_states and state in published_states):
            errors.append(f"worker status transition inventory differs for {state}")
    for variable in ("SUDO_USER", "SUDO_UID", "SUDO_GID", "TERM"):
        if f"`{variable}`" not in launcher_doc:
            errors.append(f"environment contract missing {variable}")

    binding_sources = [read("guest/dtb/tegra210-ape.dts"),
                       read("host/tools/linux_image.c")]
    patches = sorted((ROOT / "guest/kernel/patches").glob("*.patch"))
    guest_additions = "\n".join(
        line[1:] for patch in patches for line in patch.read_text().splitlines()
        if line.startswith("+") and not line.startswith("+++")
    )
    bindings = inventory(r'"(tuxonape,[\w-]+)"',
                         "\n".join([*binding_sources, guest_additions]), "guest DT identifiers")
    binding_docs = "\n".join(read(path) for path in (
        "docs/architecture/a9-linux.md", "docs/architecture/ape-service.md",
        "docs/implementation/a9-linux.md",
    ))
    require("project Device Tree contracts", bindings,
            set(re.findall(r"(tuxonape,[\w-]+)`", binding_docs)))
    image_builder = binding_sources[1]
    chosen_contract = {
        "/chosen/tuxonape,nfs-export": "guest/buildroot/rootfs-overlay/etc/init.d/S41ape-nfs",
        "/chosen/tuxonape,nfs-root": "guest/buildroot/nfsroot-init",
    }
    for path, consumer in chosen_contract.items():
        name = path.split("/")[-1]
        if (not re.search(r'fdt_setprop_string\(dtb, chosen, "' + name + '"', image_builder)
                or not re.search(r'fdt_delprop\(dtb, chosen, "' + name + '"', image_builder)
                or "/proc/device-tree" + path not in read(consumer)
                or not re.search(r"^\| `" + path + r"` \| .*NUL-terminated", service_architecture, re.M)):
            errors.append(f"Device Tree string contract differs for {path}")
    symbols = inventory(r"EXPORT_SYMBOL(?:_GPL)?\((\w+)\)", guest_additions,
                        "guest exported symbols")
    require("guest exported symbol contracts", symbols,
            set(re.findall(r"^### `(\w+)\(\)`", read("docs/implementation/a9-linux.md"), re.M)))
    paths = inventory(r'^\w+=\"\$runtime_dir/([\w.-]+)\"$', launcher, "runtime endpoints")
    require("runtime endpoint contracts", paths,
            set(re.findall(r"`([\w.-]+)`", launcher_doc)))
    classified = {}
    for names, classification in re.findall(
            r"^\| (.+?) \| (Operator-facing|Component-private|Implementation-private|Legacy) \|",
            launcher_doc, re.M):
        classified.update(dict.fromkeys(re.findall(r"`([\w./-]+)`", names), classification))
    require("classified runtime endpoints", paths,
            set(classified))
    startup_paths = inventory(r'"\$startup_request/(lease|commit|committed)"',
                              launcher, "startup request endpoints")
    require("classified startup request endpoints",
            {"startup.XXXXXX"} | {"startup.XXXXXX/" + name for name in startup_paths},
            {name for name, kind in classified.items() if kind == "Implementation-private"})
    if classified.get("controller.pid") != "Legacy":
        errors.append("controller.pid must remain classified as Legacy")
    signals = inventory(r"sigaction\((SIG\w+),", read("host/tools/ape_session.c"),
                        "worker signals")
    require("worker signal contracts", signals,
            set(re.findall(r"`(SIG\w+)`", launcher_doc)))
    sent = inventory(r'kill -([A-Z0-9]+) "\$(?:controlled_apectl|apectl_pid|worker)"',
                     launcher, "launcher signals sent to worker")
    require("launcher-to-worker signal handlers", {"SIG" + signal for signal in sent}, signals)
    attrs = inventory(r"DEVICE_ATTR_(?:RO|RW|WO)\((\w+)\)",
                      driver + guest_additions, "sysfs attributes")
    attribute_docs = kmd + read("docs/implementation/a9-linux.md")
    require("sysfs attribute contracts", attrs,
            set(re.findall(r"`(?:[^`\n]*/)?(\w+)`", attribute_docs)))
    for endpoint in ("start.state", "last-status", "network.state", "nat-cleanup.state"):
        if not re.search(r"^\| `" + re.escape(endpoint) + r"` \| Implementation-private \| .+ \|$",
                         launcher_doc, re.M):
            errors.append(f"missing ownership and lifetime row for {endpoint}")
    if errors:
        raise SystemExit("\n".join(errors))
def main():
    from unittest.mock import patch

    validate()
    mutations = (
        ("scripts/ape-linux", '\nnew="$runtime_dir/new-endpoint"\n', "missing new-endpoint"),
        ("host/module/ape_linux_host.c", "\nDEVICE_ATTR_RO(new_probe);\n", "new_probe"),
        ("scripts/ape-linux", '\nkill -USR2 "$worker"\n', "SIGUSR2"),
    )
    for source, addition, expected in mutations:
        with patch(__name__ + ".read", side_effect=lambda path:
                   (ROOT / path).read_text() + (addition if path == source else "")):
            try:
                validate()
            except SystemExit as error:
                if expected not in str(error):
                    raise
            else:
                raise AssertionError(f"inventory accepted undocumented {expected}")
    original = read("docs/implementation/ape-linux.md")
    with patch(__name__ + ".read", side_effect=lambda path:
               original.replace("| Legacy |", "| Operator-facing |")
               if path == "docs/implementation/ape-linux.md" else (ROOT / path).read_text()):
        try:
            validate()
        except SystemExit as error:
            if "must remain classified as Legacy" not in str(error):
                raise
        else:
            raise AssertionError("inventory accepted wrong legacy classification")
    for source, before, after, expected in (
        ("docs/implementation/diagnostics.md", "`boot-linux`, `check-image`",
         "`boot-linux`, `pty`", "worker invocation pty --ram-size"),
        ("scripts/ape-linux", "default_ram_size=256M", "default_ram_size=128M",
         "launcher default default_ram_size"),
        ("host/module/ape_linux_host.c", "default_ram_mb = 64", "default_ram_mb = 96",
         "KMD default default_ram_mb"),
        ("host/tools/linux_image.c", 'fdt_setprop_string(dtb, chosen, "tuxonape,nfs-root"',
         'fdt_setprop_u32(dtb, chosen, "tuxonape,nfs-root"', "Device Tree string contract"),
        ("docs/architecture/ape-service.md", 'state "running" as Running',
         'state "active" as Running', "worker status transition inventory"),
    ):
        def mutated(path):
            original = (ROOT / path).read_text()
            return original.replace(before, after, 1) if path == source else original

        with patch(__name__ + ".read", side_effect=mutated):
            try:
                validate()
            except SystemExit as error:
                if expected not in str(error):
                    raise
            else:
                raise AssertionError(f"inventory accepted mutation in {source}")
    print("Interface inventory and negative cases: passed")


if __name__ == "__main__":
    main()
