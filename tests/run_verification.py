#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Run traceable verification cases and retain standalone result evidence."""

import argparse
import contextlib
import datetime
import fcntl
import hashlib
import html
import io
import json
import os
import platform
import re
import shlex
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from urllib.parse import quote_from_bytes

from verification_artifacts import MANAGED_LOG_DIR, preserve_runtime_logs, runtime_log_snapshot


ROOT = Path(__file__).resolve().parents[1]
GRAPH_PATH = ROOT / "docs/traceability.json"
RESULT_ROOT = ROOT / "build/test-results"
LATEST_PATH = RESULT_ROOT / "latest.json"
ALLOWED_MODES = {"automated", "manual"}
ALLOWED_SUITES = {"component", "system"}
DESIGN_PAGES = {
	"docs/verification/system.md": "verification_system_design.html",
	"docs/verification/components.md": "verification_component_design.html",
}


def utc_now():
	"""Return a timezone-qualified UTC timestamp."""
	return datetime.datetime.now(datetime.timezone.utc).replace(
		microsecond=0).isoformat().replace("+00:00", "Z")


def run_output(arguments):
	"""Return stripped command output, or None when it is unavailable."""
	try:
		return subprocess.check_output(
			arguments, cwd=str(ROOT), stderr=subprocess.DEVNULL,
			encoding="utf-8", errors="backslashreplace").strip()
	except (OSError, subprocess.CalledProcessError):
		return None


def load_graph():
	"""Load verification definitions and derive their directly verified features."""
	graph = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
	fragments = graph["fragments"]
	cases = {}
	for identifier, fragment in fragments.items():
		if not identifier.startswith("verification."):
			continue
		execution = fragment.get("execution")
		if not isinstance(execution, dict):
			raise ValueError("{} lacks execution metadata".format(identifier))
		mode = execution.get("mode")
		suite = execution.get("suite")
		hardware = execution.get("hardware")
		default = execution.get("default", True)
		command = execution.get("command")
		build_targets = execution.get("build_targets", [])
		if (not isinstance(build_targets, list) or
				any(not isinstance(target, str) or not re.fullmatch(r'[a-z][a-z0-9-]*', target)
				    for target in build_targets) or len(set(build_targets)) != len(build_targets)):
			raise ValueError('{} has invalid build targets'.format(identifier))
		if hardware and not build_targets:
			raise ValueError('{} has no hardware preparation targets'.format(identifier))
		if any(target in {'clean', 'distclean'} or target.startswith('clean-') or
		       target.endswith(('-clean', '-distclean')) for target in build_targets):
			raise ValueError('{} selects destructive preparation'.format(identifier))
		if mode not in ALLOWED_MODES or suite not in ALLOWED_SUITES:
			raise ValueError("{} has invalid execution metadata".format(identifier))
		if not isinstance(hardware, bool):
			raise ValueError("{} lacks a hardware boolean".format(identifier))
		if not isinstance(default, bool):
			raise ValueError("{} has an invalid default selector".format(identifier))
		if mode == "automated" and (not isinstance(command, list) or not command):
			raise ValueError("{} lacks an automated command".format(identifier))
		if mode == "manual" and command is not None:
			raise ValueError("{} defines a command for a manual case".format(identifier))
		location = fragment["location"]
		expected_suite = {
			"docs/verification/components.md": "component",
			"docs/verification/system.md": "system",
		}.get(location.get("document"))
		if suite != expected_suite:
			raise ValueError(
				"{} suite does not match its verification design".format(identifier))
		def related_features(relation):
			return [
				{"id": source, "name": candidate["name"], "location": candidate["location"]}
				for source, candidate in fragments.items()
				if identifier in candidate.get(relation, [])
			]

		cases[identifier] = {
			"id": identifier,
			"name": fragment["name"].replace("Verification — ", "", 1),
			"location": location,
			"mode": mode,
			"suite": suite,
			"hardware": hardware,
			"default": default,
			"command": command,
			"build_targets": build_targets,
			"verifies": related_features("verified_by"),
			"exercises": related_features("exercised_by"),
		}
	return cases


def read_key_values(path):
	"""Read simple KEY=VALUE metadata without executing it."""
	values = {}
	if not path.is_file():
		return values
	for line in path.read_text(encoding="utf-8").splitlines():
		line = line.strip()
		if not line or line.startswith("#") or "=" not in line:
			continue
		key, value = line.split("=", 1)
		values[key.strip()] = value.strip().strip("\"'")
	return values


def abi_version():
	"""Read the public APE KMD ABI version from its authoritative header."""
	text = (ROOT / "include/uapi/ape_linux.h").read_text(encoding="utf-8")
	match = re.search(r"^#define APE_LINUX_ABI_VERSION (\d+)U$", text,
	                  re.MULTILINE)
	return int(match.group(1)) if match else None


def device_tree_text(name):
	"""Read one host device-tree identity property when sysfs exposes it."""
	for base in (Path("/sys/firmware/devicetree/base"), Path("/proc/device-tree")):
		path = base / name
		try:
			return path.read_bytes().rstrip(b"\0").replace(b"\0", b", ").decode(
				"utf-8", errors="replace")
		except OSError:
			continue
	return None


def parse_l4t_release(raw):
	"""Parse NVIDIA's /etc/nv_tegra_release identity without hiding its source."""
	if not raw:
		return None
	identity = {"raw": raw}
	match = re.match(
		r"^# R(?P<release>\d+) \(release\), REVISION: (?P<revision>[^,]+), "
		r"GCID: (?P<gcid>[^,]+), BOARD: (?P<board>[^,]+), "
		r"EABI: (?P<eabi>[^,]+), DATE: (?P<date>.+)$", raw)
	if match:
		identity.update(match.groupdict())
		identity["version"] = "R{}.{}".format(
			identity["release"], identity["revision"])
	return identity


def package_version(name):
	"""Return one installed Debian package version, if dpkg knows it."""
	return run_output(["dpkg-query", "-W", "-f=${Version}", name])


def memory_total_kib():
	"""Return MemTotal from procfs without recording transient free-memory state."""
	try:
		for line in Path("/proc/meminfo").read_text(encoding="utf-8").splitlines():
			match = re.match(r"^MemTotal:\s+(\d+)\s+kB$", line)
			if match:
				return int(match.group(1))
	except OSError:
		pass
	return None


def file_identity(path):
	"""Return stable identity fields for one built host artifact."""
	try:
		display_path = path.relative_to(ROOT)
	except ValueError:
		display_path = path
	try:
		data = path.read_bytes()
	except OSError:
		return {}
	return {
		"path": str(display_path),
		"size": len(data),
		"sha256": hashlib.sha256(data).hexdigest(),
	}


def reset_stage_inputs(environ):
	"""Use the same explicit values for the command and its evidence."""
	defaults = {
		"APE_TEST_MONITOR": "build/guest/monitor/monitor.bin",
		"APE_TEST_RAM_SIZE": "256M",
		"APE_TEST_UNDEFINED_SP": "8000e000",
		"APE_TEST_IRQ_SP": "8000e800",
	}
	settings = {name: environ.get(name) or value for name, value in defaults.items()}
	monitor = ROOT / settings["APE_TEST_MONITOR"]
	settings["APE_TEST_MONITOR"] = str(monitor)
	paths = {
		"monitor": monitor,
		"device_tree": ROOT / "build/guest/dtb/tegra210-ape.dtb",
		"apectl": ROOT / "build/host/tools/apectl",
		"ape_kmd": ROOT / "build/host/module/ape_linux_host.ko",
	}
	for probe in ("handoff-test", "fault-test", "cpu-probe", "timer-irq-test"):
		paths[probe] = ROOT / ("build/diagnostic/probes/" + probe + ".bin")
	return {"settings": settings, "files": {
		name: file_identity(path) or {"path": str(path), "available": False}
		for name, path in paths.items()
	}}


def collect_metadata():
	"""Capture the configuration needed to interpret one verification run."""
	status = run_output(["git", "status", "--porcelain"])
	metadata = {
		"repository": {
			"revision": run_output(["git", "rev-parse", "HEAD"]),
			"dirty": bool(status),
		},
		"environment": {
			"hostname": socket.gethostname(),
			"board_model": device_tree_text("model"),
			"board_compatible": device_tree_text("compatible"),
			"memory_total_kib": memory_total_kib(),
			"online_cpus": os.cpu_count(),
			"machine": platform.machine(),
			"host_kernel": platform.release(),
			"host_os": read_key_values(Path("/etc/os-release")),
			"l4t": parse_l4t_release(run_output(
				["head", "-n", "1", "/etc/nv_tegra_release"])),
			"nvidia_packages": {
				name: package_version(name) for name in (
					"nvidia-l4t-core", "nvidia-l4t-kernel",
					"nvidia-l4t-kernel-headers")
			},
			"python": platform.python_version(),
			"ape_kmd_abi": abi_version(),
		},
		"host_artifacts": {
			"ape_kmd": file_identity(
				ROOT / "build/host/module/ape_linux_host.ko"),
		},
		"source_pins": {},
		"image_manifests": {
			"buildroot": read_key_values(
				ROOT / "build/ape-image-manifest.txt"),
			"ubuntu": read_key_values(
				ROOT / "build/ape-image-manifest-ubuntu.txt"),
		},
	}
	metadata["source_pins"].update(read_key_values(ROOT / "guest/versions.env"))
	metadata["source_pins"].update(
		read_key_values(ROOT / "guest/ubuntu/version.env"))
	metadata["source_pins"].update(
		read_key_values(ROOT / "host/unfs3/version.env"))
	return metadata


def result_directory(requested, revision):
	"""Create a unique run directory without replacing earlier evidence."""
	if requested:
		path = Path(requested).resolve()
		try:
			path.relative_to(RESULT_ROOT.resolve())
		except ValueError:
			raise ValueError("result directory must be below {}".format(RESULT_ROOT))
		if path.exists() and any(path.iterdir()):
			raise ValueError("result directory is not empty: {}".format(path))
		path.mkdir(parents=True, exist_ok=True)
		(path / ".reserved").touch(exist_ok=False)
		return path
	stamp = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
	short_revision = (revision or "unknown")[:12]
	base = RESULT_ROOT / "runs" / "{}-{}".format(stamp, short_revision)
	path = base
	index = 2
	while True:
		try:
			path.mkdir(parents=True)
			return path
		except FileExistsError:
			path = Path("{}-{}".format(base, index))
			index += 1


class CaseInterrupted(Exception):
	"""A handled signal that interrupts the active verification case."""


class RunCancellation:
	"""Keep the first signal pending through case cleanup and report publication."""

	def __init__(self):
		self.number = None
		self.active = False
		self.publishing = False

	def finalize_execution(self):
		self.publishing = True
		return self.number

	def intercept(self, number, _frame):
		if self.number is None and not self.publishing:
			self.number = number
			if self.active:
				raise CaseInterrupted()

	@contextlib.contextmanager
	def installed(self):
		handlers = {}
		try:
			for number in (signal.SIGINT, signal.SIGTERM, signal.SIGHUP):
				handlers[number] = signal.signal(number, self.intercept)
			yield
		finally:
			for number, previous in handlers.items():
				signal.signal(number, previous)


def append_case_log(path, message):
	try:
		with path.open("a", encoding="utf-8") as output:
			output.write(message)
	except OSError as error:
		print("Could not write case log: {}".format(error), file=sys.stderr)


def case_artifacts(directory, diagnostics):
	"""List actual diagnostics files relative to the run, without following symlinks."""
	try:
		if not diagnostics.is_dir() or diagnostics.is_symlink():
			return []
		return [path.relative_to(directory).as_posix()
		        for path in sorted(diagnostics.iterdir())
		        if path.is_file() and not path.is_symlink()]
	except OSError as error:
		print("Could not list case artifacts: {}".format(error), file=sys.stderr)
		return []


def case_group_active(group):
	"""Check Linux process-group membership without counting exited zombies."""
	try:
		os.killpg(group, 0)
	except ProcessLookupError:
		return False
	except PermissionError:
		return True
	uncertain = False
	saw_exited_members = False
	try:
		for entry in Path("/proc").iterdir():
			if not entry.name.isdigit():
				continue
			try:
				stat = (entry / "stat").read_text(errors="replace")
			except (FileNotFoundError, ProcessLookupError):
				continue
			except OSError:
				uncertain = True
				continue
			try:
				state, _, pgid = stat.rsplit(")", 1)[1].split()[:3]
				member_group = int(pgid)
			except (IndexError, ValueError):
				uncertain = True
				continue
			if member_group == group:
				if state not in {"Z", "X"}:
					return True
				saw_exited_members = True
	except OSError:
		uncertain = True
	if saw_exited_members and not uncertain:
		return False
	# A live but invisible process group is not evidence that cleanup finished.
	try:
		os.killpg(group, 0)
	except ProcessLookupError:
		return False
	except PermissionError:
		pass
	return True


def wait_case_group(group, deadline):
	while case_group_active(group):
		remaining = deadline - time.monotonic()
		if remaining <= 0:
			return False
		time.sleep(min(remaining, 0.05))
	return True


def finish_interrupted_case(process, number, output, timeout=45):
	"""Give the case time to release its resources before escalating."""
	deadline = time.monotonic() + timeout
	if process.poll() is None:
		try:
			process.send_signal(number)
		except ProcessLookupError:
			pass
		except PermissionError:
			output.write("Case cleanup could not signal the leader.\n")
	drained = False
	try:
		tail, _ = process.communicate(timeout=timeout)
	except subprocess.TimeoutExpired:
		pass
	else:
		drained = True
		if tail:
			output.write(tail)
		if wait_case_group(process.pid, deadline):
			return
	try:
		os.killpg(process.pid, signal.SIGKILL)
	except ProcessLookupError:
		pass
	except PermissionError:
		output.write("Case cleanup could not signal all remaining group members.\n")
	else:
		output.write("Case cleanup exceeded its grace period; sent SIGKILL to the process group.\n")
	deadline = time.monotonic() + 5
	if not drained:
		try:
			tail, _ = process.communicate(timeout=5)
		except subprocess.TimeoutExpired:
			# A detached descendant may still hold the pipe. Reap the leader.
			process.wait(timeout=5)
			output.write("Case output is still open; check for detached resources.\n")
		else:
			if tail:
				output.write(tail)
	if not wait_case_group(process.pid, deadline):
		output.write("Case process group exit was not confirmed; check ownership before reusing hardware.\n")


def run_case(case, directory, cancellation=None):
	"""Execute one command, using the suite's signal handler when provided."""
	if cancellation is None:
		cancellation = RunCancellation()
		with cancellation.installed():
			return run_case(case, directory, cancellation)
	identifier = case["id"]
	command = case["command"]
	inputs = {}
	if identifier == "verification.reset-stage-diagnostics":
		inputs = reset_stage_inputs(os.environ)
		command = command[:1] + ["env"] + [
			"{}={}".format(name, value) for name, value in sorted(inputs["settings"].items())
		] + command[1:]
	log_name = identifier.replace(".", "-") + ".log"
	log_path = directory / log_name
	diagnostics = directory / (log_path.stem + "-diagnostics")
	runtime = MANAGED_LOG_DIR
	before = runtime_log_snapshot(runtime) if case["hardware"] else {}
	started_at = utc_now()
	started = time.monotonic()
	exit_code = None
	error = None
	print("\n== {} ==".format(case["name"]), flush=True)
	print("$ {}".format(" ".join(shlex.quote(item) for item in command)),
	      flush=True)
	process = None
	cleanup_output = io.StringIO()
	try:
		with log_path.open("w", encoding="utf-8") as output:
			try:
				process = subprocess.Popen(
					command, cwd=str(ROOT), stdout=subprocess.PIPE,
					stderr=subprocess.STDOUT, encoding="utf-8", errors="backslashreplace", bufsize=1,
					pass_fds=jobserver_fds(),
					# Keep the sudo terminal while giving cancellation its own group.
					start_new_session=not case["hardware"],
					preexec_fn=os.setpgrp if case["hardware"] else None,
					env=dict(os.environ, TUXONAPE_VERIFY_ARTIFACTS=str(directory.resolve()),
					         TUXONAPE_VERIFY_CASE_DIAGNOSTICS=str(diagnostics.resolve())))
				cancellation.active = True
				if cancellation.number is not None:
					raise CaseInterrupted()
				for line in process.stdout:
					output.write(line)
					sys.stdout.write(line)
				exit_code = process.wait()
				cancellation.active = False
			except (CaseInterrupted, OSError, UnicodeError) as exception:
				cancellation.active = False
				error = ("Case interrupted by signal {}".format(cancellation.number)
				         if cancellation.number is not None else str(exception))
				if process is not None:
					finish_interrupted_case(
						process, cancellation.number or signal.SIGTERM, cleanup_output)
					exit_code = process.returncode
			finally:
				cancellation.active = False
				if process is not None:
					process.stdout.close()
	except (OSError, UnicodeError, subprocess.TimeoutExpired) as exception:
		cleanup_output.write("Case output or cleanup error: {}\n".format(exception))
		error = error or str(exception)
	if error is not None:
		append_case_log(log_path, cleanup_output.getvalue() + error + "\n")
	interruption = cancellation.number

	status = ("interrupted" if interruption is not None else
	          "passed" if exit_code == 0 and error is None else "failed")
	if case["hardware"] and status != "passed":
		try:
			with log_path.open("a", encoding="utf-8") as output:
				preserve_runtime_logs(runtime, before, diagnostics, messages=output)
				if diagnostics.is_dir():
					output.write("Case diagnostics: {}\n".format(diagnostics.name))
		except OSError as exception:
			print("Could not retain case diagnostics: {}".format(exception), file=sys.stderr)

	return {
		"result_id": "{}/{}".format(directory.name, identifier),
		"verification_id": identifier,
		"name": case["name"],
		"upstream": {
			"relation": "result_of",
			"fragment_id": identifier,
			"location": case["location"],
		},
		"suite": case["suite"],
		"hardware": case["hardware"],
		"mode": case["mode"],
		"status": status,
		"command": command,
		"inputs": inputs,
		"started_at": started_at,
		"duration_seconds": round(time.monotonic() - started, 3),
		"exit_code": exit_code,
		"signal": interruption,
		"error": error,
		"log": log_name,
		"cleanup_diagnostics": log_name,
		"artifacts": case_artifacts(directory, diagnostics),
		"verifies": case["verifies"],
		"exercises": case.get("exercises", []),
	}


def not_run_result(case):
	"""Describe a design that was outside this invocation's selection."""
	return {
		"result_id": None,
		"verification_id": case["id"],
		"name": case["name"],
		"upstream": {
			"relation": "result_of",
			"fragment_id": case["id"],
			"location": case["location"],
		},
		"suite": case["suite"],
		"hardware": case["hardware"],
		"mode": case["mode"],
		"status": "not-run",
		"command": case["command"],
		"cleanup_diagnostics": None,
		"verifies": case["verifies"],
		"exercises": case.get("exercises", []),
	}


def atomic_json(path, value):
	"""Replace a JSON artifact only after its complete content is durable."""
	path.parent.mkdir(parents=True, exist_ok=True)
	temporary = path.with_name(path.name + ".tmp.{}".format(os.getpid()))
	with temporary.open("w", encoding="utf-8") as output:
		json.dump(value, output, indent=2, sort_keys=True)
		output.write("\n")
		output.flush()
		os.fsync(output.fileno())
	os.replace(str(temporary), str(path))


def html_page(title, body):
	"""Wrap a standalone evidence page in compact, readable styling."""
	return """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{}</title>
<style>
body {{ font: 16px/1.5 system-ui, sans-serif; margin: 2rem auto; max-width: 1100px;
       padding: 0 1.2rem; color: #25364a; }}
h1, h2 {{ color: #123b64; }} table {{ border-collapse: collapse; width: 100%; }}
th, td {{ border: 1px solid #c9d5df; padding: .5rem; text-align: left;
          vertical-align: top; }} th {{ background: #e9f2f9; }}
code {{ background: #edf2f6; padding: .1rem .25rem; }}
.passed {{ color: #08783e; font-weight: 700; }}
.failed {{ color: #b42318; font-weight: 700; }}
.interrupted {{ color: #9a5800; }}
.not-run {{ color: #687586; }}
</style></head><body>{}</body></html>
""".format(html.escape(title), body)


def feature_names(result):
	"""Render directly traced feature names for an HTML table."""
	groups = []
	for key in ("verifies", "exercises"):
		items = result.get(key, [])
		if items:
			groups.append("<b>{}</b><br>{}".format(key.capitalize(), "<br>".join(
				"<code>{}</code> — {}".format(html.escape(item["id"]), html.escape(item["name"]))
				for item in items)))
	return "<br>".join(groups) or "&mdash;"


def write_run_html(path, report):
	"""Write the human-readable view of one immutable run report."""
	rows = []
	for result in report["results"]:
		log = result.get("log")
		log_link = '<a href="{}">log</a>'.format(html.escape(log)) if log else "&mdash;"
		for artifact in result.get("artifacts", []):
			label = os.fsencode(Path(artifact).name).decode("utf-8", "backslashreplace")
			log_link += '<br><a href="{}">{}</a>'.format(
				quote_from_bytes(os.fsencode(artifact)), html.escape(label))
		command = result.get("command")
		command_text = " ".join(shlex.quote(item) for item in command) if command else "manual"
		rows.append(
			"<tr><td><code>{}</code><br>{}</td><td class=\"{}\">{}</td>"
			"<td><code>{}</code></td><td>{}</td><td>{}</td></tr>".format(
				html.escape(result["verification_id"]), html.escape(result["name"]),
				result["status"], result["status"], html.escape(command_text),
				feature_names(result), log_link))
	repository = report["metadata"]["repository"]
	environment = report["metadata"]["environment"]
	l4t = environment.get("l4t") or {}
	host_os = environment.get("host_os") or {}
	nvidia_packages = environment.get("nvidia_packages") or {}
	module = report["metadata"].get("host_artifacts", {}).get("ape_kmd", {})
	configuration_rows = (
		("Board", environment.get("board_model")),
		("Compatible", environment.get("board_compatible")),
		("Host memory", "{} KiB".format(environment["memory_total_kib"])
		 if environment.get("memory_total_kib") is not None else None),
		("Online CPUs", environment.get("online_cpus")),
		("Host OS", host_os.get("PRETTY_NAME")),
		("Jetson Linux / L4T", l4t.get("version") or l4t.get("raw")),
		("L4T GCID", l4t.get("gcid")),
		("Host kernel", environment.get("host_kernel")),
		("nvidia-l4t-core", nvidia_packages.get("nvidia-l4t-core")),
		("nvidia-l4t-kernel", nvidia_packages.get("nvidia-l4t-kernel")),
		("nvidia-l4t-kernel-headers",
		 nvidia_packages.get("nvidia-l4t-kernel-headers")),
		("APE KMD ABI", environment.get("ape_kmd_abi")),
		("APE KMD SHA-256", module.get("sha256")),
	)
	configuration = "\n".join(
		"<tr><th>{}</th><td><code>{}</code></td></tr>".format(
			html.escape(str(label)), html.escape(str(value)))
		for label, value in configuration_rows if value is not None)
	body = """<h1>TuxOnAPE verification run</h1>
<p><b>Run:</b> <code>{run}</code><br>
<b>Outcome:</b> <span class="{outcome}">{outcome}</span><br>
<b>Started:</b> {started}<br><b>Duration:</b> {duration:.3f} s<br>
<b>Revision:</b> <code>{revision}</code>{dirty}</p>
<p><a href="report.json">Machine-readable report</a></p>
<h2>Tested configuration</h2>
<table><tbody>{configuration}</tbody></table>
<h2>Results</h2>
<table><thead><tr><th>Verification design</th><th>Result</th><th>Command</th>
<th>Recorded coverage</th><th>Evidence</th></tr></thead>
<tbody>{rows}</tbody></table>""".format(
		run=html.escape(report["run_id"]), outcome=report["outcome"],
		started=html.escape(report["started_at"]),
		duration=report["duration_seconds"],
		revision=html.escape(repository.get("revision") or "unknown"),
		dirty=" (dirty worktree)" if repository["dirty"] else "",
		configuration=configuration,
		rows="\n".join(rows))
	path.write_text(html_page("TuxOnAPE verification run", body), encoding="utf-8")


def update_latest(report, report_directory, cases):
	RESULT_ROOT.mkdir(parents=True, exist_ok=True)
	with (RESULT_ROOT / '.latest.lock').open('a') as lock:
		fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
		merge_latest(report, report_directory, cases)


def merge_latest(report, report_directory, cases):
	"""Update the stable per-design index without discarding older run evidence."""
	latest = {"schema_version": 1, "generated_at": utc_now(), "cases": {}}
	if LATEST_PATH.is_file():
		try:
			loaded = json.loads(LATEST_PATH.read_text(encoding="utf-8"))
			if loaded.get("schema_version") == 1:
				latest["cases"] = loaded.get("cases", {})
		except (ValueError, OSError):
			pass
	report_link = os.path.relpath(report_directory / "report.html", RESULT_ROOT)
	for result in report["results"]:
		if result["status"] == "not-run":
			continue
		latest["cases"][result["verification_id"]] = {
			"result_id": result["result_id"],
			"upstream": result["upstream"],
			"name": result["name"],
			"status": result["status"],
			"run_id": report["run_id"],
			"started_at": result["started_at"],
			"duration_seconds": result["duration_seconds"],
			"revision": report["metadata"]["repository"]["revision"],
			"dirty": report["metadata"]["repository"]["dirty"],
			"report": report_link,
			"log": os.path.relpath(report_directory / result["log"], RESULT_ROOT),
			"verifies": result["verifies"],
			"exercises": result.get("exercises", []),
		}
	latest["generated_at"] = utc_now()
	atomic_json(LATEST_PATH, latest)
	temporary_html = RESULT_ROOT / ".latest.html.tmp"
	write_latest_html(temporary_html, latest, cases)
	temporary_html.replace(RESULT_ROOT / "latest.html")


def latest_evidence_notice(latest, cases):
	"""Distinguish a rolling per-case index from clean, coherent run evidence."""
	entries = [latest.get('cases', {})[key] for key in cases
	           if key in latest.get('cases', {})]
	revisions = {entry['revision'] for entry in entries if entry.get('revision')}
	dirty = sum(bool(entry.get('dirty')) for entry in entries)
	unknown = sum(not entry.get('revision') or entry.get('dirty') is None
	              for entry in entries)
	return ('This is a rolling per-case index, not a single qualified run. '
	        'Retained entries span {} source revision(s), including {} '
	        'dirty-worktree result(s) and {} with incomplete source identity; '
	        '{} case(s) have no local execution. Dirty-worktree results are '
	        'development evidence. For one coherent execution, inspect its '
	        'timestamped report, selected cases, source identity, and configuration.').format(
	            len(revisions), dirty, unknown, len(cases) - len(entries))


def write_latest_html(path, latest, cases):
	"""Write a stable test-design-to-latest-result index."""
	rows = []
	for identifier, case in sorted(cases.items()):
		entry = latest["cases"].get(identifier)
		if entry:
			report = '<a href="{}">{}</a>'.format(
				html.escape(entry["report"]), html.escape(entry["run_id"]))
			status = entry["status"]
			when = html.escape(entry["started_at"])
			revision = html.escape((entry.get("revision") or "unknown")[:12])
			if entry.get('dirty'):
				revision += ' (dirty worktree)'
		else:
			report = "&mdash;"
			status = "not-run"
			when = "&mdash;"
			revision = "&mdash;"
		rows.append(
			"<tr id=\"{}\"><td><code>{}</code><br>{}</td>"
			"<td class=\"{}\">{}</td><td>{}</td><td>{}</td><td>{}</td><td>{}</td></tr>".format(
				html.escape(identifier), html.escape(identifier), html.escape(case["name"]),
				status, status, when, revision, report, feature_names(entry or {})))
	body = """<h1>Latest TuxOnAPE verification results</h1>
<p>This mutable index points from each verification design to its newest retained
execution. Timestamped run directories remain the immutable evidence.</p>
<p>{notice}</p>
<table><thead><tr><th>Verification design</th><th>Latest status</th><th>Executed</th>
<th>Revision</th><th>Run report</th><th>Recorded coverage</th></tr></thead><tbody>{}</tbody></table>""".format(
		"\n".join(rows), notice=html.escape(latest_evidence_notice(latest, cases)))
	path.write_text(html_page("Latest TuxOnAPE verification results", body),
	                encoding="utf-8")


def verification_scope(fragments):
	"""Derive verification through allocation/decomposition, never dependencies.

	An ancestor link describes verification scope, not execution or a pass. Stop
	each upward branch at its nearest explicitly verified ancestor, retaining
	distinct ancestor paths without inventing component-level test ownership.
	"""
	parents = {}
	for identifier, fragment in fragments.items():
		for relation in ('allocated_to', 'decomposed_to'):
			for child in fragment.get(relation, []):
				parents.setdefault(child, []).append(identifier)
	result = {}
	for identifier, fragment in fragments.items():
		if identifier.startswith('verification.'):
			continue
		exercises = list(fragment.get('exercised_by', []))
		if not exercises and (fragment.get('allocated_to') or fragment.get('decomposed_to')):
			continue
		direct = list(fragment.get('verified_by', []))
		via, seen = {}, set()
		pending = [] if direct else list(parents.get(identifier, []))
		while pending:
			ancestor = pending.pop()
			if ancestor in seen:
				continue
			seen.add(ancestor)
			tests = fragments[ancestor].get('verified_by', [])
			if tests:
				via[ancestor] = list(tests)
			else:
				pending.extend(parents.get(ancestor, []))
		result[identifier] = {
			'direct': direct, 'via': via,
			'exercises': exercises,
		}
	return result


def scope_html(graph):
	"""Report inherited and exercise links without asserting measured coverage."""
	fragments = graph['fragments']
	# Reuse the stable document identifiers used by the main documentation.
	sys.path.insert(0, str(ROOT / 'docs'))
	from page_ids import PAGE_IDS
	def link(identifier):
		fragment = fragments[identifier]
		location = fragment['location']
		return '<a href="{}#{}">{}</a>'.format(
			html.escape(PAGE_IDS[location['document']] + '.html'),
			html.escape(location['anchor']), html.escape(fragment['name']))
	rows = []
	for identifier, scope in sorted(verification_scope(fragments).items()):
		if scope['direct'] and not scope['exercises']:
			continue
		via = []
		for ancestor, tests in sorted(scope['via'].items()):
			via.append('{}: {}'.format(link(ancestor), ', '.join(link(t) for t in tests)))
		designs = ', '.join(link(t) for t in scope['direct']) or '<br/>'.join(via)
		exercises = ', '.join(link(t) for t in scope['exercises'])
		rows.append('<tr><td>{}</td><td>{}</td><td>{}</td></tr>'.format(
			link(identifier), designs or '<b>No direct or inherited verification</b>',
			exercises or '—'))
	return ('<h2>Verification linkage scope</h2>'
		'<p>This table lists leaf contracts and features without a direct verification link '
		'and features explicitly exercised by a system case. '
		'Ancestor links identify the declared broader verification scope, not an isolated '
		'component test, demonstrated behavioral coverage, or a current passing result. '
		'Only allocation and decomposition are followed; consuming an interface does not '
		'inherit its tests. Exercise links identify participation in a system scenario.</p>'
		'<table><tr><th>Feature or contract</th>'
		'<th>Direct or inherited verification designs</th>'
		'<th>System cases exercising the component</th></tr>'
		+ ''.join(rows) + '</table>')


def doxygen_escape(value):
	"""Escape dynamic evidence text embedded in a Doxygen comment."""
	return str(value).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def result_anchor(identifier):
	"""Return the stable Doxygen anchor for one verification fragment."""
	return "result_" + re.sub(r"[^a-z0-9]+", "_", identifier.lower()).strip("_")


def full_run_baseline(cases):
	"""Find the newest clean passing run covering the current automated suite."""
	required = {key for key, case in cases.items() if case["mode"] == "automated"}
	for path in sorted((RESULT_ROOT / "runs").glob("*/report.json"), reverse=True):
		try:
			report = json.loads(path.read_text(encoding="utf-8"))
			repository = report["metadata"]["repository"]
			passed = {case["verification_id"] for case in report["results"]
			          if case["status"] == "passed"}
			if (report["outcome"] == "passed" and repository["dirty"] is False
			    and repository["revision"] and required and required <= passed):
				return ("On {} (UTC), all {} current automated cases passed on clean "
				        "revision `{}`. Full report: `build/test-results/runs/{}/report.html`.".format(
					        report["started_at"][:10], len(required), repository["revision"],
					        path.parent.name))
		except (OSError, ValueError, KeyError, TypeError):
			continue
	return "No retained clean run has passed every current automated case."


def write_doxygen_results(path, cases):
	"""Generate the documentation's stable latest-evidence page."""
	latest = {"cases": {}}
	if LATEST_PATH.is_file():
		latest = json.loads(LATEST_PATH.read_text(encoding="utf-8"))
	lines = [
		"/**", " * @page verification_results Verification Results", " *",
		" * This generated view links every verification design to its latest",
		" * locally retained execution. An old pass is evidence for its recorded",
		" * revision and configuration, not an assertion about the current tree.", " *",
		" * <h2>Full-suite baseline</h2>",
		" * " + doxygen_escape(full_run_baseline(cases)), " *",
	]
	lines.extend([' * ' + latest_evidence_notice(latest, cases), ' *'])
	for identifier, case in sorted(cases.items()):
		entry = latest.get("cases", {}).get(identifier)
		design_page = DESIGN_PAGES[case["location"]["document"]]
		design_link = "{}#{}".format(design_page, case["location"]["anchor"])
		lines.extend([
			" * @anchor {}".format(result_anchor(identifier)),
			" * <h2>{}</h2>".format(doxygen_escape(case["name"])),
			' * <blockquote class="doxtable"><p><b>Upstream — result of</b></p>',
			' * <ul><li><a href="{}">{}</a></li></ul></blockquote>'.format(
				doxygen_escape(design_link), doxygen_escape(case["name"])),
			" *", " * - **Verification ID:** `{}`".format(identifier),
			" * - **Mode:** {} ({})".format(case["mode"], case["suite"]),
		])
		if entry:
			lines.extend([
				" * - **Latest status:** **{}**".format(entry["status"]),
				" * - **Executed:** {}".format(doxygen_escape(entry["started_at"])),
				" * - **Revision:** `{}`{}".format(
					doxygen_escape(entry.get("revision") or "unknown"),
					" (dirty worktree)" if entry.get("dirty") else ""),
				" * - **Run ID:** `{}`".format(doxygen_escape(entry["run_id"])),
				" * - **Local evidence:** `build/test-results/{}`".format(
					doxygen_escape(entry["report"])),
			])
			for key in ("verifies", "exercises"):
				if entry.get(key):
					lines.append(" * - **{}:** {}".format(key.capitalize(),
						", ".join(doxygen_escape(item["name"]) for item in entry[key])))

		else:
			lines.append(" * - **Latest status:** **not run locally**")
		lines.append(" *")
	graph = json.loads(GRAPH_PATH.read_text(encoding="utf-8"))
	lines.extend(' * ' + line for line in scope_html(graph).splitlines())
	lines.extend([" */", ""])
	path.parent.mkdir(parents=True, exist_ok=True)
	path.write_text("\n".join(lines), encoding="utf-8")


def list_cases(cases):
	"""Print available designs and their execution policy."""
	for identifier, case in sorted(cases.items()):
		command = " ".join(case["command"] or []) or "manual"
		print("{}\t{}\t{}\t{}\t{}\t{}".format(
			identifier, case["suite"], case["mode"],
			"hardware" if case["hardware"] else "hardware-free",
			"default" if case["default"] else "explicit", command))
		if case['build_targets']:
			print('  prepare: ' + ' '.join(case['build_targets']))


def select_cases(cases, suites=None, identifiers=None, all_hardware=False, all_automated=False):
	"""Select suite defaults, explicit cases, or all eligible automated cases."""
	if all_automated:
		return {key for key, case in cases.items() if case['mode'] == 'automated'}
	selected = set(identifiers or [])
	if all_hardware:
		selected.update(key for key, case in cases.items()
		                if case['hardware'] and case['mode'] == 'automated')
	for suite in suites or ([] if selected or all_hardware else ['component']):
		selected.update(key for key, case in cases.items()
		                if case['suite'] == suite and case['mode'] == 'automated'
		                and case['default'])
	unknown = selected - set(cases)
	if unknown:
		raise ValueError('unknown verification case: ' + ', '.join(sorted(unknown)))
	if any(cases[key]['mode'] != 'automated' for key in selected):
		raise ValueError('manual cases cannot be executed automatically')
	return selected


def preparation_targets(cases, selected):
	"""Combine case-owned preparation into one deduplicated Make invocation."""
	return sorted({target for key in selected for target in cases[key]['build_targets']})


def jobserver_fds():
	"""Keep GNU Make's pipe jobserver usable across Python subprocesses."""
	match = re.search(r'--jobserver-(?:auth|fds)=(\d+),(\d+)', os.environ.get('MAKEFLAGS', ''))
	if not match:
		return ()  # FIFO jobservers need no inherited descriptors.
	fds = tuple(map(int, match.groups()))
	try:
		for descriptor in fds:
			os.fstat(descriptor)
	except OSError:
		return ()
	return fds


def make_dry_run():
	"""Recursive '+' recipes run under make -n; never execute tests there."""
	words = os.environ.get('MAKEFLAGS', '').split()
	return bool(words and re.fullmatch(r'-?[A-Za-z]+', words[0]) and 'n' in words[0])


@contextlib.contextmanager
def hardware_lock(enabled):
	"""Serialize hardware preparation and execution across runner processes."""
	if not enabled:
		yield
		return
	RESULT_ROOT.mkdir(parents=True, exist_ok=True)
	with (RESULT_ROOT / '.hardware.lock').open('a') as lock:
		try:
			fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
		except BlockingIOError:
			raise ValueError('another hardware verification run is active')
		try:
			yield
		finally:
			fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def hardware_preflight():
	if os.geteuid() == 0:
		raise ValueError('run hardware verification as the ordinary host user, not sudo make')
	if subprocess.call([str(ROOT / 'scripts/ape-linux'), '_service-running']) == 0:
		raise ValueError('APE Service is running; stop it before hardware verification')
	modules = Path('/proc/modules').read_text().splitlines()
	if any(line.split()[0] in {'nvadsp', 'ape_linux_host'} for line in modules):
		raise ValueError('an APE driver is loaded; release it before hardware verification')


@contextlib.contextmanager
def hardware_authorization(enabled, interval=60):
	if not enabled:
		yield None
		return
	print('Hardware verification requires sudo for build preparation and APE control.',
	      flush=True)
	if subprocess.call(['sudo', '-n', 'true']):
		try:
			terminal = open('/dev/tty', 'rb', buffering=0)
		except OSError:
			raise ValueError('sudo needs a password; run verification from a terminal')
		with terminal:
			subprocess.check_call(['sudo', '-v'], stdin=terminal)
	# A separate process keeps the runner single-threaded for the Python 3.6
	# setpgrp hook and refreshes while Make or a test owns the foreground work.
	refresh = """
import subprocess
import sys
import time

while True:
    time.sleep(float(sys.argv[1]))
    try:
        if subprocess.call(['sudo', '-n', '--', 'true'], timeout=15):
            break
    except (OSError, subprocess.TimeoutExpired):
        break
print('Sudo authorization refresh failed; no further verification cases will start.',
      file=sys.stderr, flush=True)
sys.exit(1)
"""
	with subprocess.Popen([sys.executable, '-c', refresh, str(interval)],
	                      stdin=subprocess.DEVNULL, preexec_fn=os.setpgrp) as process:
		try:
			yield process
		finally:
			if process.poll() is None:
				process.terminate()


def prepare_execution(cases, selected, hardware):
	"""Build the union of selected inputs before recording their identity."""
	targets = preparation_targets(cases, selected)
	if targets:
		print('Preparing verification inputs: ' + ' '.join(targets), flush=True)
		subprocess.check_call(shlex.split(os.environ.get('MAKE', 'make')) + targets,
		                      cwd=str(ROOT), pass_fds=jobserver_fds())
	if hardware:
		os.sync()


def parse_arguments():
	parser = argparse.ArgumentParser(description=__doc__)
	parser.add_argument("--list", action="store_true", help="list verification cases")
	parser.add_argument("--check", action="store_true",
	                    help="validate execution metadata without running tests")
	parser.add_argument("--doxygen-results", metavar="PATH",
	                    help="write the latest-results Doxygen input page")
	parser.add_argument("--suite", action="append", choices=sorted(ALLOWED_SUITES),
	                    help="run an automated suite (default: component)")
	parser.add_argument("--case", action="append", dest="selected_cases", default=[],
	                    help="run one verification fragment ID; may be repeated")
	parser.add_argument("--hardware", action="store_true",
	                    help="confirm that guarded A9 hardware tests may run")
	parser.add_argument('--all', action='store_true',
	                    help='select every automated verification case')
	parser.add_argument('--all-hardware', action='store_true',
	                    help='select every automated hardware case, including explicit component cases')
	parser.add_argument('--plan', action='store_true',
	                    help='show selected cases and build inputs without fetching, building or testing')
	parser.add_argument("--output", help="explicit empty result directory")
	return parser.parse_args()


def main():
	arguments = parse_arguments()
	try:
		cases = load_graph()
	except (OSError, ValueError, KeyError) as exception:
		print("verification metadata: {}".format(exception), file=sys.stderr)
		return 2
	if arguments.list:
		list_cases(cases)
		return 0
	if arguments.check:
		print("Verification execution metadata: {} cases: OK".format(len(cases)))
		return 0
	if arguments.doxygen_results:
		write_doxygen_results(Path(arguments.doxygen_results), cases)
		return 0

	try:
		if arguments.all and (arguments.suite or arguments.selected_cases or arguments.all_hardware):
			raise ValueError('--all cannot be combined with a suite or case selector')
		selected = select_cases(cases, arguments.suite, arguments.selected_cases,
		                        arguments.all_hardware, arguments.all)
		execute_hardware = any(cases[key]['hardware'] for key in selected)
		if arguments.plan or make_dry_run():
			print('Build inputs: ' + ' '.join(preparation_targets(cases, selected)))
			print('Cases: ' + ', '.join(sorted(selected)))
			return 0
		if execute_hardware and not arguments.hardware:
			raise ValueError('refusing hardware verification without --hardware')
		with hardware_lock(execute_hardware):
			if execute_hardware:
				hardware_preflight()
			with hardware_authorization(execute_hardware) as refresh:
				prepare_execution(cases, selected, execute_hardware)
				if refresh is not None and refresh.poll() is not None:
					raise ValueError('sudo authorization expired during build preparation')
				return execute_cases(cases, selected, arguments.output, refresh)
	except (ValueError, OSError, subprocess.CalledProcessError) as exception:
		print('Verification could not complete: ' + str(exception), file=sys.stderr)
		return 2


def execute_cases(cases, selected, output, refresh=None):
	"""Capture prepared inputs, run cases sequentially, and publish evidence."""
	metadata = collect_metadata()
	try:
		directory = result_directory(output,
		                            metadata["repository"]["revision"])
	except (OSError, ValueError) as exception:
		print(str(exception), file=sys.stderr)
		return 2
	cancellation = RunCancellation()
	with cancellation.installed():
		started_at = utc_now()
		started = time.monotonic()
		results = []
		for identifier, case in sorted(cases.items()):
			authorized = refresh is None or refresh.poll() is None
			result = (run_case(case, directory, cancellation)
			          if identifier in selected and cancellation.number is None and authorized
			          else not_run_result(case))
			results.append(result)
		interruption = cancellation.finalize_execution()
		outcome = ("interrupted" if interruption is not None else
		           "failed" if ((refresh is not None and refresh.poll() is not None) or
		                        any(item["status"] == "failed" for item in results)) else "passed")
		report = {
			"schema_version": 1,
			"run_id": directory.name,
			"started_at": started_at,
			"ended_at": utc_now(),
			"duration_seconds": round(time.monotonic() - started, 3),
			"outcome": outcome,
			"selected": sorted(selected),
			"build_targets": preparation_targets(cases, selected),
			"metadata": metadata,
			"results": results,
		}
		atomic_json(directory / "report.json", report)
		write_run_html(directory / "report.html", report)
		update_latest(report, directory, cases)
		print("\nVerification report: {}".format(directory / "report.html"))
		return 128 + interruption if interruption is not None else (0 if outcome == "passed" else 1)


if __name__ == "__main__":
	sys.exit(main())
