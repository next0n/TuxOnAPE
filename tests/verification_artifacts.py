#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Preserve changed APE Service diagnostics without masking a test result."""

import os
import shutil
import sys
import tempfile
from pathlib import Path


MANAGED_LOG_DIR = Path("/var/log/tuxonape")

LOG_NAMES = {
    "ape-linux-service.log": "service.log",
    "ape-console.log": "console.log",
    "ape-crash.log": "crash.log",
    "ape-unfs3.log": "nfs.log",
}


def identity(stat):
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns


def runtime_log_snapshot(runtime):
    snapshot = {}
    for name in LOG_NAMES:
        try:
            snapshot[name] = identity((runtime / name).stat())
        except FileNotFoundError:
            pass
        except OSError as error:
            print(f"Cannot identify verification log {name}: {error}", file=sys.stderr)
            # Without a baseline it may belong to a prior case.
            snapshot[name] = None
    return snapshot


def preserve_runtime_logs(runtime, before, destination, messages=None):
    """Keep this case's changed logs, including just the appended crash data."""
    for source_name, name in LOG_NAMES.items():
        try:
            with (runtime / source_name).open("rb") as source:
                current = identity(os.fstat(source.fileno()))
                previous = before.get(source_name)
                target = destination / name
                if target.exists() or current == previous or (source_name in before and previous is None):
                    continue
                if source_name == "ape-crash.log" and previous and current[:2] == previous[:2]:
                    if current[2] <= previous[2]:
                        continue
                    source.seek(previous[2])
                destination.mkdir(parents=True, exist_ok=True)
                # Publish only complete copies and allow the runner to retry a
                # failed case-side copy after the process has exited.
                with tempfile.NamedTemporaryFile(dir=destination) as output:
                    shutil.copyfileobj(source, output)
                    output.flush()
                    os.link(output.name, str(target))
        except FileNotFoundError:
            continue
        except OSError as error:
            print(f"Cannot preserve verification log {source_name}: {error}",
                  file=messages if messages is not None else sys.stderr)
