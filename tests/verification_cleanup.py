#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Defer cancellation while cases acquire and release owned resources."""

import signal
import sys
from contextlib import ExitStack, contextmanager


class Cancellation:
    """Defer signals across resource acquisition and cleanup."""
    def __init__(self):
        self.depth = 0
        self.pending = None

    def handle(self, number, _frame):
        if self.pending is None:
            self.pending = number
            if not self.depth:
                raise SystemExit(128 + number)

    @contextmanager
    def defer(self, deliver=True):
        self.depth += 1
        try:
            yield
        finally:
            self.depth -= 1
        if deliver and not self.depth and self.pending is not None:
            raise SystemExit(128 + self.pending)

    def install(self, stack):
        for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
            previous = signal.signal(number, self.handle)
            stack.callback(signal.signal, number, previous)


@contextmanager
def cleanup_scope(cancellation=None):
    stack = ExitStack()
    cancellation = cancellation or Cancellation()

    def close(deliver):
        with cancellation.defer(deliver=deliver):
            stack.close()

    try:
        yield stack
    except BaseException:
        try:
            close(False)
        except Exception as cleanup_error:
            print(f'Verification cleanup failed: {cleanup_error}', file=sys.stderr)
        raise
    else:
        close(True)
