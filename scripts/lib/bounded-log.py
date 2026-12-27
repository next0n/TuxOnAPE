#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Drain one managed output stream and retain its two most recent log files."""

import os
import stat
import sys


def open_log(path):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | os.O_NONBLOCK, 0o644)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
            raise OSError("expected a regular file with one link")
        os.fchmod(fd, 0o644)
        os.ftruncate(fd, 0)
        return os.fdopen(fd, "wb", buffering=0)
    except BaseException:
        os.close(fd)
        raise


def capture(path, limit, source):
    output = None
    size = 0
    failed = False
    try:
        while True:
            data = source.read1(65536)
            if not data:
                return
            if failed:
                continue
            try:
                if output is None:
                    output = open_log(path)
                remaining = memoryview(data)
                while remaining:
                    if size == limit:
                        output.close()
                        output = None
                        os.replace(path, path + ".1")
                        output = open_log(path)
                        size = 0
                    written = output.write(remaining[:limit - size])
                    if not written:
                        raise OSError("log write made no progress")
                    size += written
                    remaining = remaining[written:]
            except OSError as error:
                failed = True
                try:
                    print("cannot capture {}: {}".format(path, error), file=sys.stderr)
                except OSError:
                    pass
    finally:
        if output is not None:
            output.close()


if __name__ == "__main__":
    capture(sys.argv[1], 8 * 1024 * 1024, sys.stdin.buffer)
