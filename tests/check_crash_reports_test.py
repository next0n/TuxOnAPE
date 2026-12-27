#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Hardware-free negative fixtures for the crash-test oracle."""

import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from check_crash_reports import current_run_bytes, validate


def report(kind="oops", sequence=2):
    panic = kind == "panic"
    description = "APE crash-reporting self-test" if panic else "Oops - undefined instruction"
    header = (f"=== APE Linux crash now ===\ntype: {kind}\ngeneration: 1\n"
              f"sequence: {sequence}\ncpu: 0\npid: 42\n"
              f"flags: {0 if panic else 1:#04x}\ndescription: {description}\n")
    if not panic:
        header += "register source: unconsumed die context\n"
        header += " ".join("r{}=12345678".format(i) for i in range(18)) + "\n"
    log = "Kernel panic - not syncing: APE crash-reporting self-test\n" if panic else ""
    return header + "\n--- kernel log (0 bytes) ---\n" + log + "=== end APE Linux crash ===\n"


class CrashOracleTest(unittest.TestCase):
    def test_valid_reports(self):
        validate(report(), "oops")
        validate(report() + report("panic", 4), "panic")

    def test_rotation(self):
        with TemporaryDirectory() as directory:
            active = Path(directory) / "crash.log"
            active.write_text("old\n")
            inode = active.stat().st_ino
            active.write_text("old\n" + report())
            active.rename(active.with_suffix(".log.1"))
            active.write_text(report("panic", 4))
            validate(current_run_bytes(active, 4, inode).decode(), "panic")

    def test_invalid_reports(self):
        valid = report() + report("panic", 4)
        for bad in [valid.replace("=== end APE Linux crash ===", "", 1),
                    valid.replace("generation: 1", "generation: 2", 1),
                    valid.replace("sequence: 4", "sequence: 3"),
                    valid.replace("sequence: 4", "sequence: 2"),
                    valid.replace("flags: 0x00", "flags: 0x11"),
                    valid.replace("r15=12345678", "r15=00000000", 1),
                    valid.replace("r17=12345678", "", 1),
                    report() + report("panic", 4).replace("flags: 0x00", "flags: 0x00\nr0=87654321"),
                    report("panic", 4), valid + report("panic", 6)]:
            with self.subTest(report=bad):
                with self.assertRaises(ValueError):
                    validate(bad, "panic")


if __name__ == "__main__":
    unittest.main()
