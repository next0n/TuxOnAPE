#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Boot the Linux diagnostic profile and exercise its retained console."""

import os
from pathlib import Path
import re
import select
import subprocess
import time
import uuid

from verification_cleanup import Cancellation, cleanup_scope


ROOT = Path(__file__).resolve().parents[1]
LAUNCHER = ROOT / "scripts/ape-linux"
CONSOLE = Path("/run/tuxonape/ape-console")
RESPONSE_TIMEOUT = 30


def wait_for_console(fd, pattern, description):
    deadline = time.monotonic() + RESPONSE_TIMEOUT
    output = b""
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        readable, _, _ = select.select([fd], [], [], remaining)
        if not readable:
            break
        chunk = os.read(fd, 4096)
        if not chunk:
            raise RuntimeError(f"console closed while waiting for {description}")
        output = (output + chunk)[-65536:]
        match = re.search(pattern, output)
        if match:
            print(match.group().decode("ascii", errors="replace").strip())
            return
    raise RuntimeError(
        f"timed out waiting for {description}. Last console bytes: {output[-512:]!r}"
    )


def send_command(fd, command):
    data = command + b"\r"
    if os.write(fd, data) != len(data):
        raise RuntimeError(f"short write for diagnostic command {command!r}")


def check_console():
    marker = b"diagnostic-" + uuid.uuid4().hex.encode("ascii")
    fd = os.open(CONSOLE, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    try:
        wait_for_console(fd, rb"(?m)^ape# ", "the diagnostic prompt")
        send_command(fd, b"echo " + marker)
        # Require command output on its own line, even if the guest TTY
        # echoes the entered command.
        wait_for_console(
            fd, rb"(?m)^(?:ape# )?" + marker + rb"\r*\n", "the echo reply"
        )
        send_command(fd, b"meminfo")
        wait_for_console(
            fd, rb"(?m)^(?:ape# )?MemTotal:[ \t]+[1-9][0-9]*[ \t]+kB\r*\n",
            "a positive MemTotal from /proc/meminfo",
        )
    finally:
        os.close(fd)


def main():
    if os.geteuid() == 0:
        raise RuntimeError("run as the ordinary host user, not through sudo")
    if subprocess.run(["sudo", "-n", "true"]).returncode:
        raise RuntimeError("cached sudo authorization required. Run sudo -v first.")
    if subprocess.run([str(LAUNCHER), "_service-running"]).returncode == 0:
        raise RuntimeError("stop the running APE Service before testing")
    modules = {line.split()[0] for line in Path("/proc/modules").read_text().splitlines()}
    if modules & {"ape_linux_host", "nvadsp"}:
        raise RuntimeError("release both APE drivers before testing")

    cancellation = Cancellation()
    with cleanup_scope(cancellation) as cleanup:
        cancellation.install(cleanup)
        cleanup.callback(subprocess.run, [str(LAUNCHER), "stop"], check=True, timeout=25)
        subprocess.run([str(LAUNCHER), "start", "diagnostic"], check=True, timeout=60)
        check_console()
    if CONSOLE.is_symlink() or CONSOLE.exists():
        raise RuntimeError("the console endpoint survived service cleanup")
    print("APE Linux diagnostic profile: passed")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        raise SystemExit(f"diagnostic-profile: {error}")
