#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Check derived verification scope without executing test commands."""

import unittest
import concurrent.futures
import io
import json
from unittest import mock
import os
from pathlib import Path
import signal
import subprocess
import sys
import tempfile
import time

import run_verification as runner
from run_verification import latest_evidence_notice, scope_html, verification_scope


class EvidenceTest(unittest.TestCase):
    def test_baseline_uses_newest_complete_clean_passing_run(self):
        cases = dict(a={"mode": "automated"}, b={"mode": "automated"},
                     c={"mode": "manual"})
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(runner, "RESULT_ROOT", root):
                self.assertIn("No retained clean run", runner.full_run_baseline(cases))
                for day, outcome, dirty, passed in (
                    (19, "passed", False, ["a", "b"]),
                    (20, "passed", False, ["a", "b"]),
                    (21, "passed", False, ["a"]),
                    (22, "passed", True, ["a", "b"]),
                    (23, "failed", False, ["a", "b"]),
                ):
                    path = root / "runs" / "202612{}T000000Z".format(day) / "report.json"
                    path.parent.mkdir(parents=True)
                    path.write_text(json.dumps({
                        "started_at": "2026-12-{}T00:00:00Z".format(day),
                        "outcome": outcome,
                        "metadata": {"repository": {"revision": "rev-{}".format(day), "dirty": dirty}},
                        "results": [{"verification_id": key, "status": "passed"} for key in passed],
                    }))
                summary = runner.full_run_baseline(cases)
                self.assertIn("2026-12-20 (UTC), all 2 current automated cases passed", summary)
                self.assertIn("rev-20", summary)

    def test_finalized_outcome_ignores_first_publication_signal(self):
        key = "verification.runtime-fairness"
        case = dict(runner.load_graph()[key], command=["true"], hardware=False)
        publish = runner.atomic_json

        def signal_at_report_commit(path, data):
            os.kill(os.getpid(), signal.SIGTERM)
            publish(path, data)

        with tempfile.TemporaryDirectory() as output:
            directory = Path(output)
            with mock.patch.object(runner, "result_directory", return_value=directory), \
                 mock.patch.object(runner, "update_latest") as latest, \
                 mock.patch.object(runner, "atomic_json", side_effect=signal_at_report_commit):
                status = runner.execute_cases({key: case}, {key}, output)
            self.assertEqual(status, 0)
            latest.assert_called_once()
            report = json.loads((directory / "report.json").read_text())
        self.assertEqual(report["outcome"], "passed")
        self.assertEqual(report["results"][0]["status"], "passed")

    def test_reset_stage_evidence_records_external_image_and_parameters(self):
        with tempfile.TemporaryDirectory() as directory:
            image = Path(directory) / "replacement monitor.bin"
            image.write_bytes(b"replacement")
            inputs = runner.reset_stage_inputs({
                "APE_TEST_MONITOR": str(image), "APE_TEST_RAM_SIZE": "128M",
                "APE_TEST_UNDEFINED_SP": "8000f000",
            })
        self.assertEqual(inputs["settings"]["APE_TEST_RAM_SIZE"], "128M")
        self.assertEqual(inputs["settings"]["APE_TEST_UNDEFINED_SP"], "8000f000")
        self.assertEqual(inputs["settings"]["APE_TEST_IRQ_SP"], "8000e800")
        self.assertEqual(inputs["files"]["monitor"]["path"], str(image))
        self.assertEqual(inputs["files"]["monitor"]["size"], 11)
        self.assertEqual(len(inputs["files"]["monitor"]["sha256"]), 64)
        self.assertIn("timer-irq-test", inputs["files"])

    def test_failed_hardware_case_retains_only_changed_diagnostics(self):
        case = dict(runner.load_graph()["verification.runtime-observability"], command=[
            sys.executable, "-c", r"""
from pathlib import Path
Path("run/ape-linux-service.log").write_text("current service log")
with Path("run/ape-crash.log").open("a") as log:
    log.write("current crash\n")
raise SystemExit(7)
"""])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runtime = root / "run"
            runtime.mkdir()
            (runtime / "ape-console.log").write_text("old console")
            (runtime / "ape-crash.log").write_text("old crash\n")
            with mock.patch.object(runner, "ROOT", root), \
                 mock.patch.object(runner, "MANAGED_LOG_DIR", runtime):
                result = runner.run_case(case, root)
            stem = Path(result["log"]).stem
            diagnostics = root / (stem + "-diagnostics")
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["exit_code"], 7)
            self.assertEqual((diagnostics / "service.log").read_text(), "current service log")
            self.assertEqual((diagnostics / "crash.log").read_text(), "current crash\n")
            self.assertFalse((diagnostics / "console.log").exists())
            expected = ["{}/{}".format(diagnostics.name, name)
                        for name in ("crash.log", "service.log")]
            self.assertEqual(result["artifacts"], expected)
            report = {"run_id": "test", "started_at": "today", "outcome": "failed",
                      "duration_seconds": 0.0, "metadata": {
                          "repository": {"revision": "test", "dirty": False}, "environment": {},
                      }, "results": [result]}
            runner.write_run_html(root / "report.html", report)
            for path in expected:
                self.assertIn('href="{}"'.format(path), (root / "report.html").read_text())

    def test_output_failure_reaps_case(self):
        case = dict(runner.load_graph()["verification.guest-rtc-snapshot"], command=[
            sys.executable, "-c", """
import os
import signal
import sys
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
signal.alarm(5)
os.write(1, bytes([255, 10]))
signal.pause()
"""])

        class BrokenDisplay(io.StringIO):
            def write(self, text):
                if text == "\\xff\n":
                    raise OSError("display closed")
                return super().write(text)

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            with mock.patch.object(runner.sys, "stdout", BrokenDisplay()):
                result = runner.run_case(case, root)
            self.assertEqual(result["status"], "failed")
            self.assertEqual(result["exit_code"], 0)
            body = (root / result["log"]).read_text()
            self.assertIn("\\xff", body)
            self.assertIn("display closed", body)

    def test_parallel_evidence_writers_keep_both_cases(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            latest = root / "latest.json"

            def publish(identifier):
                report = {
                    "run_id": identifier,
                    "metadata": {"repository": {"revision": "test", "dirty": False}},
                    "results": [{
                        "verification_id": identifier, "result_id": identifier,
                        "upstream": {}, "name": identifier, "status": "passed",
                        "started_at": "today", "duration_seconds": 0,
                        "log": "case.log", "verifies": [],
                    }],
                }
                runner.update_latest(report, root / identifier, {})

            with mock.patch.object(runner, "RESULT_ROOT", root), \
                 mock.patch.object(runner, "LATEST_PATH", latest), \
                 concurrent.futures.ThreadPoolExecutor(2) as executor:
                list(executor.map(publish, ("first", "second")))
            self.assertEqual(set(json.loads(latest.read_text())["cases"]),
                             {"first", "second"})
            self.assertTrue((root / "latest.html").is_file())

    def test_exercised_features_are_retained_separately(self):
        cases = runner.load_graph()
        identifier = "verification.runtime-fairness"
        case = dict(cases[identifier], command=["true"])
        directly_verified = {"system.console-transport", "system.ethernet-transport",
                             "system.reset-reboot-and-shutdown"}
        self.assertEqual({item["id"] for item in case["verifies"]}, directly_verified)
        exercise = {"service.runtime-event-dispatch"}
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            latest = root / "latest.json"
            with mock.patch.object(runner, "RESULT_ROOT", root), \
                 mock.patch.object(runner, "LATEST_PATH", latest):
                result = runner.run_case(case, root)
                self.assertEqual({item["id"] for item in result["exercises"]}, exercise)
                report = {
                    "run_id": "test", "started_at": "today", "outcome": "passed",
                    "duration_seconds": 0.0, "metadata": {
                        "repository": {"revision": "test", "dirty": False},
                        "environment": {},
                    },
                    "results": [result],
                }
                runner.atomic_json(root / "report.json", report)
                saved = json.loads((root / "report.json").read_text())
                self.assertEqual(saved["results"][0]["exercises"], result["exercises"])
                runner.write_run_html(root / "report.html", report)
                runner.update_latest(report, root, {identifier: case})
                entry = json.loads(latest.read_text())["cases"][identifier]
                self.assertEqual(entry["exercises"], result["exercises"])
                runner.write_doxygen_results(root / "results.dox", {identifier: case})
                for name in ("report.html", "latest.html", "results.dox"):
                    body = (root / name).read_text()
                    self.assertIn("Exercises", body)
                    self.assertIn("Runtime Event Dispatch", body)
                entry.pop("exercises")
                latest.write_text(json.dumps({"schema_version": 1, "cases": {identifier: entry}}))
                runner.write_doxygen_results(root / "results.dox", {identifier: case})
                self.assertNotIn("Exercises", (root / "results.dox").read_text())

    def test_signal_to_runner_reaps_active_case(self):
        cases = runner.load_graph()
        identifier = "verification.runtime-fairness"
        remaining = "verification.runtime-observability"
        case = dict(cases[identifier], command=[
            sys.executable, "-c", """
import os
import signal
import sys

def cleanup(number, frame):
    print("case cleanup complete", flush=True)
    sys.exit(0)

signal.signal(signal.SIGTERM, cleanup)
signal.alarm(5)
os.write(1, bytes([255, 10]))
signal.pause()
"""])
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "interrupted-run"
            metadata = {"repository": {"revision": "test", "dirty": False}, "environment": {}}
            preserve = runner.preserve_runtime_logs
            publish = runner.atomic_json

            class InterruptingDisplay(io.StringIO):
                def write(self, text):
                    if text == "\\xff\n":
                        os.kill(os.getpid(), signal.SIGTERM)
                    return super().write(text)

            def signal_during_preservation(*args, **kwargs):
                os.kill(os.getpid(), signal.SIGTERM)
                return preserve(*args, **kwargs)

            def signal_during_publication(path, data):
                os.kill(os.getpid(), signal.SIGTERM)
                return publish(path, data)

            with mock.patch.object(runner, "collect_metadata", return_value=metadata), \
                 mock.patch.object(runner, "RESULT_ROOT", root), \
                 mock.patch.object(runner, "LATEST_PATH", root / "latest.json"), \
                 mock.patch.object(runner.sys, "stdout", InterruptingDisplay()), \
                 mock.patch.object(runner, "preserve_runtime_logs",
                                   side_effect=signal_during_preservation) as preserve_mock, \
                 mock.patch.object(runner, "atomic_json", side_effect=signal_during_publication) as publish_mock:
                selected = {identifier: case, remaining: cases[remaining]}
                status = runner.execute_cases(selected, set(selected), output)
            preserve_mock.assert_called_once()
            self.assertEqual(publish_mock.call_count, 2)
            self.assertEqual(status, 128 + signal.SIGTERM)
            report = json.loads((output / "report.json").read_text())
            self.assertEqual(report["outcome"], "interrupted")
            result, skipped = report["results"]
            self.assertEqual(result["status"], "interrupted")
            self.assertEqual(result["signal"], signal.SIGTERM)
            self.assertEqual(result["exit_code"], 0)
            self.assertIn("case cleanup complete", (output / result["log"]).read_text())
            self.assertIn("\\xff", (output / result["log"]).read_text())
            self.assertEqual(skipped["verification_id"], remaining)
            self.assertEqual(skipped["status"], "not-run")

    def test_uncertain_group_inspection_does_not_confirm_exit(self):
        def member(pid, stat=None, error=None):
            entry = mock.MagicMock(name=str(pid))
            entry.name = str(pid)
            entry.__truediv__ = mock.Mock(return_value=mock.Mock())
            entry.__truediv__.return_value.read_text.return_value = stat
            entry.__truediv__.return_value.read_text.side_effect = error
            return entry

        zombie = member(1234, "1234 (name) Z 1 1234")
        denied = member(4321, error=PermissionError())
        malformed = member(4321, "4321 (unfinished")
        with mock.patch.object(runner.os, "killpg"):
            for entries, active in (([zombie], False), ([zombie, denied], True),
                                    ([zombie, malformed], True), ([], True)):
                with self.subTest(active=active, entries=len(entries)), \
                     mock.patch.object(runner, "Path") as path:
                    path.return_value.iterdir.return_value = entries
                    self.assertIs(runner.case_group_active(1234), active)
            with mock.patch.object(runner, "Path") as path:
                path.return_value.iterdir.side_effect = PermissionError()
                self.assertTrue(runner.case_group_active(1234))
        with mock.patch.object(runner.os, "killpg",
                               side_effect=[None, ProcessLookupError()]), \
             mock.patch.object(runner, "Path") as path:
            path.return_value.iterdir.return_value = []
            self.assertFalse(runner.case_group_active(1234))

    def test_case_cleanup_timeout_kills_process_group(self):
        process = mock.Mock(pid=1234)
        process.poll.return_value = None
        process.communicate.side_effect = [
            subprocess.TimeoutExpired("case", 1), ("last output\n", None),
        ]
        output = mock.Mock()
        with mock.patch.object(runner.os, "killpg") as kill_group, \
             mock.patch.object(runner, "case_group_active", return_value=False):
            runner.finish_interrupted_case(process, signal.SIGTERM, output, timeout=1)
        process.send_signal.assert_called_once_with(signal.SIGTERM)
        kill_group.assert_called_once_with(1234, signal.SIGKILL)
        self.assertEqual(process.communicate.call_args_list,
                         [mock.call(timeout=1), mock.call(timeout=5)])
        output.write.assert_any_call("last output\n")

    def test_cancellation_reaps_descendants_that_redirect_output(self):
        command = [sys.executable, "-c", """
import signal
import subprocess
import sys

signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(20)"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
print(child.pid, flush=True)
signal.pause()
"""]
        with subprocess.Popen(command, start_new_session=True, stdout=subprocess.PIPE,
                              universal_newlines=True) as process:
            try:
                self.assertGreater(int(process.stdout.readline()), 0)
                output = io.StringIO()
                runner.finish_interrupted_case(process, signal.SIGTERM, output, timeout=1)
                self.assertEqual(process.returncode, 0)
                self.assertIn("sent SIGKILL to the process group", output.getvalue())
                self.assertFalse(runner.case_group_active(process.pid))
            finally:
                if runner.case_group_active(process.pid):
                    os.killpg(process.pid, signal.SIGKILL)

    def test_explicit_empty_output_is_reserved_once(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            output = root / "explicit"
            output.mkdir()
            with mock.patch.object(runner, "RESULT_ROOT", root):
                self.assertEqual(runner.result_directory(str(output), "test"), output)
                with self.assertRaises(ValueError):
                    runner.result_directory(str(output), "test")


class ScopeTest(unittest.TestCase):
    def test_hardware_selection_includes_explicit_component_case(self):
        cases = runner.load_graph()
        hardware = runner.select_cases(cases, all_hardware=True)
        self.assertEqual(len(hardware), 17)
        self.assertIn('verification.kmd-control-boundary', hardware)
        system = runner.select_cases(cases, suites=['system'])
        self.assertEqual(len(system), 16)
        self.assertIn('verification.linux-diagnostic-profile', system)
        self.assertIn('verification.outbound-nat', system)
        self.assertIn('verification.runtime-fairness', system)
        self.assertNotIn('verification.kmd-control-boundary', system)
        targets = runner.preparation_targets(cases, hardware)
        self.assertEqual(len(targets), len(set(targets)))
        self.assertTrue({'buildroot', 'ubuntu', 'diagnostic-probes', 'host-test-tools'} <= set(targets))
        self.assertEqual(runner.preparation_targets(cases, {'verification.kmd-control-boundary'}),
                         ['host-module', 'host-test-tools'])

    def test_full_selection_includes_all_automated_cases_in_one_run(self):
        cases = runner.load_graph()
        expected = {key for key, case in cases.items() if case["mode"] == "automated"}
        self.assertEqual(runner.select_cases(cases, all_automated=True), expected)
        self.assertTrue(any(not cases[key]["hardware"] for key in expected))
        self.assertIn("verification.kmd-control-boundary", expected)
        with mock.patch.object(runner, "hardware_lock"), \
                mock.patch.object(runner, "hardware_preflight"), \
                mock.patch.object(runner, "hardware_authorization", return_value=mock.MagicMock(__enter__=mock.Mock(return_value=None))), \
                mock.patch.object(runner, "prepare_execution") as prepare, \
                mock.patch.object(runner, "execute_cases", return_value=0) as execute:
            with mock.patch("sys.argv", ["runner", "--all"]):
                self.assertEqual(runner.main(), 2)
            prepare.assert_not_called()
            execute.assert_not_called()
            with mock.patch("sys.argv", ["runner", "--all", "--hardware"]):
                self.assertEqual(runner.main(), 0)
            prepare.assert_called_once_with(cases, expected, True)
            execute.assert_called_once_with(cases, expected, None, None)

    def test_plan_and_missing_acknowledgement_never_prepare_or_execute(self):
        with mock.patch.object(runner, 'prepare_execution') as prepare, \
                mock.patch.object(runner, 'execute_cases') as execute:
            with mock.patch('sys.argv', ['runner', '--all-hardware', '--plan']):
                self.assertEqual(runner.main(), 0)
            with mock.patch('sys.argv', ['runner', '--all-hardware']):
                self.assertEqual(runner.main(), 2)
            with mock.patch('sys.argv', ['runner', '--case', 'verification.unknown']):
                self.assertEqual(runner.main(), 2)
            prepare.assert_not_called()
            execute.assert_not_called()

    def test_make_dry_run_does_not_execute_recursive_recipe(self):
        with mock.patch.dict(os.environ, {'MAKEFLAGS': 'n -j2 --jobserver-auth=3,4'}), \
                mock.patch('sys.argv', ['runner', '--all-hardware', '--hardware']), \
                mock.patch.object(runner, 'prepare_execution') as prepare:
            self.assertEqual(runner.main(), 0)
            prepare.assert_not_called()

    def test_hardware_authorization_refreshes_until_context_exits(self):
        with tempfile.TemporaryDirectory() as directory:
            sudo = Path(directory) / 'sudo'
            log = Path(directory) / 'sudo.log'
            sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$*" >> "$SUDO_LOG"\n')
            sudo.chmod(0o755)
            with mock.patch.dict(os.environ, {'PATH': directory + ':' + os.environ['PATH'],
                                              'SUDO_LOG': str(log)}):
                with runner.hardware_authorization(True, interval=0.01) as refresh:
                    deadline = time.monotonic() + 5
                    while log.read_text().count('-n -- true') < 2 and time.monotonic() < deadline:
                        time.sleep(0.01)
                    self.assertIsNone(refresh.poll())
                    self.assertGreaterEqual(log.read_text().count('-n -- true'), 2)
                self.assertIsNotNone(refresh.poll())
                self.assertEqual(log.read_text().splitlines()[0], '-n true')

    def test_hardware_case_keeps_session_and_owns_process_group(self):
        key = 'verification.ubuntu-nfs-root'
        command = [sys.executable, '-c',
                   'import os, sys; assert os.getsid(0) == int(sys.argv[1]); '
                   'assert os.getpgrp() == os.getpid()', str(os.getsid(0))]
        case = dict(runner.load_graph()[key], command=command)
        with tempfile.TemporaryDirectory() as directory:
            result = runner.run_case(case, Path(directory))
        self.assertEqual(result['status'], 'passed')

    def test_password_prompt_uses_terminal_once(self):
        with mock.patch.object(runner.subprocess, 'call', return_value=1), \
                mock.patch('builtins.open', mock.mock_open()) as terminal, \
                mock.patch.object(runner.subprocess, 'check_call') as authorize, \
                mock.patch.object(runner.subprocess, 'Popen'):
            with runner.hardware_authorization(True):
                pass
            terminal.assert_called_once_with('/dev/tty', 'rb', buffering=0)
            authorize.assert_called_once_with(['sudo', '-v'],
                                              stdin=terminal.return_value.__enter__.return_value)

    def test_hardware_runs_are_exclusive(self):
        with tempfile.TemporaryDirectory() as directory, \
                mock.patch.object(runner, 'RESULT_ROOT', Path(directory)):
            with runner.hardware_lock(True):
                with self.assertRaises(ValueError):
                    with runner.hardware_lock(True):
                        self.fail('concurrent hardware owner accepted')
            with runner.hardware_lock(True):
                pass

    def test_preparation_uses_one_make_and_preserves_jobserver(self):
        read_fd, write_fd = os.pipe()
        try:
            with mock.patch.dict(os.environ, {'MAKEFLAGS': '--jobserver-auth={},{}'.format(read_fd, write_fd),
                                              'MAKE': 'make'}), \
                    mock.patch.object(runner.subprocess, 'check_call') as call:
                cases = {'a': {'build_targets': ['kernel', 'monitor']},
                         'b': {'build_targets': ['kernel']}}
                runner.prepare_execution(cases, {'a', 'b'}, False)
                call.assert_called_once_with(['make', 'kernel', 'monitor'],
                                             cwd=str(runner.ROOT), pass_fds=(read_fd, write_fd))
        finally:
            os.close(read_fd)
            os.close(write_fd)

    def test_latest_evidence_identity_and_scope(self):
        notice = latest_evidence_notice({'cases': {
            'clean': {'revision': 'a', 'dirty': False},
            'dirty': {'revision': 'b', 'dirty': True},
            'unknown': {},
            'retired': {'revision': 'c', 'dirty': True},
        }}, ['clean', 'dirty', 'unknown', 'missing'])
        self.assertIn('not a single qualified run', notice)
        self.assertIn('2 source revision(s)', notice)
        self.assertIn('1 dirty-worktree result(s)', notice)
        self.assertIn('1 with incomplete source identity', notice)
        self.assertIn('1 case(s) have no local execution', notice)

    def test_allocation_decomposition_and_nearest_ancestors(self):
        fragments = {
            'root': {'decomposed_to': ['near', 'other', 'plain'],
                     'verified_by': ['verification.root']},
            'near': {'allocated_to': ['leaf'], 'verified_by': ['verification.near']},
            'other': {'decomposed_to': ['leaf']},
            'plain': {'decomposed_to': ['leaf']},
            'leaf': {},
            'direct': {'verified_by': ['verification.direct'],
                       'exercised_by': ['verification.root']},
            'unlinked': {'requires': ['interface.verified-elsewhere', {'feature': 'root'}]},
            'verification.root': {},
        }
        scope = verification_scope(fragments)
        self.assertEqual(scope['leaf']['via'], {
            'near': ['verification.near'], 'root': ['verification.root']})
        self.assertEqual(scope['direct'], {
            'direct': ['verification.direct'], 'via': {}, 'exercises': ['verification.root']})
        self.assertEqual(scope['unlinked'], {'direct': [], 'via': {}, 'exercises': []})
        self.assertNotIn('root', scope)
        self.assertNotIn('verification.root', scope)

    def test_html_does_not_claim_a_pass(self):
        fragments = {
            'parent': {'name': 'Parent', 'decomposed_to': ['leaf'],
                       'verified_by': ['verification.test'],
                       'location': {'document': 'docs/architecture/system.md', 'anchor': 'parent'}},
            'leaf': {'name': '<Leaf>', 'location': {
                'document': 'docs/architecture/ape-service.md', 'anchor': 'leaf'}},
            'unlinked': {'name': 'Unlinked', 'location': {
                'document': 'docs/architecture/shared-abi.md', 'anchor': 'unlinked'},
                'exercised_by': ['verification.test']},
            'verification.test': {'name': 'Test', 'location': {
                'document': 'docs/verification/system.md', 'anchor': 'test'}},
        }
        body = scope_html({'fragments': fragments})
        self.assertIn('&lt;Leaf&gt;', body)
        self.assertIn('architecture_system.html#parent', body)
        self.assertIn('verification_system_design.html#test', body)
        self.assertIn('No direct or inherited verification</b></td><td><a', body)
        self.assertIn('System cases exercising the component', body)
        self.assertIn('not an isolated component test', body)
        self.assertNotIn('Latest status', body)
        # Older supported Doxygen accepts table/tr/th/td, not thead/tbody.
        self.assertNotIn('<thead>', body)
        self.assertNotIn('<tbody>', body)


if __name__ == '__main__':
    unittest.main()
