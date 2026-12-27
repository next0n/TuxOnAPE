#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check complete reports appended by the guarded oops/panic scenario."""

import argparse
import os
import re
from pathlib import Path


def validate(text, phase):
    """Reject incomplete, unrelated, or inconsistent current-run records."""
    reports = re.findall(r"^=== APE Linux crash [^\n]+ ===\n(.*?)"
                         r"^=== end APE Linux crash ===$", text, re.M | re.S)
    expected = ["oops"] if phase == "oops" else ["oops", "panic"]
    if len(reports) != len(expected):
        raise ValueError("expected complete reports: " + ", ".join(expected))
    previous_sequence = 0
    for report, kind in zip(reports, expected):
        header, separator, log = report.partition("--- kernel log (")
        if not separator:
            raise ValueError("missing kernel-log section")
        fields = dict(re.findall(r"^([a-z ]+): (.*)$", header, re.M))
        sequence = int(fields.get("sequence", "0"))
        if fields.get("type") != kind or fields.get("generation") != "1":
            raise ValueError("wrong crash type or generation")
        if sequence <= previous_sequence or sequence % 2:
            raise ValueError("sequence must be increasing, positive, and even")
        previous_sequence = sequence
        if fields.get("cpu") != "0" or int(fields.get("pid", "0")) <= 0:
            raise ValueError("missing single-core task identity")
        flags = int(fields.get("flags", "0"), 0)
        panic = kind == "panic"
        registers = dict(re.findall(r"\br(\d+)\s*=([0-9a-fA-F]{8})\b", header))
        if panic:
            if flags & 17 or "register source" in fields or registers:
                raise ValueError("standalone panic reported unrelated registers")
        elif (flags & 17 != 1 or fields.get("register source") != "unconsumed die context" or
              set(registers) != {str(i) for i in range(18)} or not int(registers["15"], 16)):
            raise ValueError("expected oops die-context registers and a nonzero PC")
        description = ("APE crash-reporting self-test" if panic else
                       "Oops - undefined instruction")
        if fields.get("description") != description:
            raise ValueError("wrong trigger description")
        if panic and "Kernel panic - not syncing: APE crash-reporting self-test" not in log:
            raise ValueError("panic kernel log is missing the trigger message")


def current_run_bytes(log, offset, inode):
    """Read from the original inode or its one retained rotation."""
    if offset < 0:
        raise ValueError("negative crash log offset")
    with log.open("rb") as active:
        if inode is None:
            return active.read()
        if os.fstat(active.fileno()).st_ino == inode:
            if active.seek(0, 2) < offset:
                raise ValueError("crash log was truncated")
            active.seek(offset)
            return active.read()
        with log.with_name(log.name + ".1").open("rb") as rotated:
            if os.fstat(rotated.fileno()).st_ino != inode or rotated.seek(0, 2) < offset:
                raise ValueError("crash log history was replaced")
            rotated.seek(offset)
            return rotated.read() + active.read()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("log", type=Path)
    parser.add_argument("offset", type=int)
    parser.add_argument("phase", choices=["oops", "panic"])
    parser.add_argument("--inode", type=int)
    args = parser.parse_args()
    try:
        data = current_run_bytes(args.log, args.offset, args.inode)
        validate(data.decode("utf-8", errors="replace"), args.phase)
    except (OSError, ValueError) as error:
        parser.exit(1, "crash-report check: {}\n".format(error))


if __name__ == "__main__":
    main()
