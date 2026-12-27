#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Validate top-level guest-profile dependencies without running a build."""

from pathlib import Path
import fcntl
import re
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
MAKEFILE = ROOT / "Makefile"


def copy_checkout_guard(root):
	for name in ('scripts/checkout-path.mk', 'scripts/lib/checkout-path.sh'):
		destination = root / name
		destination.parent.mkdir(parents=True, exist_ok=True)
		shutil.copy2(str(ROOT / name), str(destination))


def logical_lines(text):
	"""Yield Makefile lines after joining backslash continuations."""
	pending = ""
	for physical in text.splitlines():
		line = pending + physical
		if line.endswith("\\"):
			pending = line[:-1] + " "
			continue
		yield line
		pending = ""
	if pending:
		yield pending


def dependency_graph(text):
	"""Return literal target dependencies from the top-level Makefile."""
	graph = {}
	for line in logical_lines(text):
		if not line or line[0].isspace() or line.startswith("#"):
			continue
		match = re.match(r"^([^:=]+):(?:[^=]|$)(.*)$", line)
		if not match:
			continue
		targets = match.group(1).split()
		dependencies = match.group(2).split("|", 1)[0].split()
		for target in targets:
			if "$" not in target and "%" not in target:
				graph.setdefault(target, set()).update(dependencies)
	return graph


def closure(graph, root):
	"""Return every literal target reachable from root, including root."""
	reachable = set()
	pending = [root]
	while pending:
		target = pending.pop()
		if target in reachable:
			continue
		reachable.add(target)
		pending.extend(graph.get(target, ()))
	return reachable


def check_build_job_policy():
	"""Run the real wrappers with a recording make instead of compiling."""
	real_make = shutil.which('make')
	with tempfile.TemporaryDirectory(prefix='ape-build-jobs-') as directory:
		path = Path(directory)
		copy_checkout_guard(path)
		(path / 'bin').mkdir()
		for component in ('kernel', 'buildroot'):
			folder = path / 'guest' / component
			folder.mkdir(parents=True)
			shutil.copy2(str(ROOT / 'guest' / component / 'build.sh'),
			             str(folder / 'build.sh'))
		(path / 'external/buildroot').mkdir(parents=True)
		(path / 'external/buildroot/Makefile').touch()
		patcher = path / 'guest/kernel/apply-patches.sh'
		patcher.write_text('#!/bin/sh\nexit 0\n')
		patcher.chmod(0o755)
		recorder = path / 'bin/make'
		recorder.write_text('#!' + sys.executable + '\n'
		                    'import json, os, sys\n'
		                    'with open(os.environ["JOB_LOG"], "a") as log:\n'
		                    ' log.write(json.dumps([sys.argv[1:], '
		                    'os.environ.get("MAKEFLAGS", "")]) + "\\n")\n')
		recorder.chmod(0o755)
		(path / 'Makefile').write_text(
			'all:\n\t+./guest/kernel/build.sh\n\t+./guest/buildroot/build.sh\n')
		env = os.environ.copy()
		for key in ('MAKEFLAGS', 'MFLAGS', 'MAKELEVEL', 'KERNEL_SRC',
		            'KERNEL_OUT', 'BUILDROOT_SRC', 'BUILDROOT_OUT', 'BUILDROOT_DL'):
			env.pop(key, None)
		env['PATH'] = str(path / 'bin') + os.pathsep + env['PATH']
		log = path / 'jobs.jsonl'
		env['JOB_LOG'] = str(log)
		for options in ([], ['-j1'], ['-j2']):
			if log.exists():
				log.unlink()
			subprocess.run([real_make] + options, cwd=directory, env=env,
			               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
			calls = [json.loads(line) for line in log.read_text().splitlines()]
			assert len(calls) == 5, calls
			assert calls[2][0][-1] == 'zImage', calls
			for arguments, flags in calls:
				assert not any(arg.startswith('-j') for arg in arguments), arguments
				if options == ['-j2']:
					assert '--jobserver-' in flags, flags
				else:
					assert '--jobserver-' not in flags, flags
		log.unlink()
		for component in ('kernel', 'buildroot'):
			subprocess.run([str(path / 'guest' / component / 'build.sh')],
			               env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
			               check=True)
		for arguments, flags in map(json.loads, log.read_text().splitlines()):
			assert not any(arg.startswith('-j') for arg in arguments), arguments
			assert not flags, flags
	print('Kernel and Buildroot serial/default/jobserver policies: passed')


def check_host_kernel_context():
	"""Verify exact context identity, invalidate failures and publication failures."""
	with tempfile.TemporaryDirectory(prefix='ape-kbuild-context-') as directory:
		root = Path(directory)
		kernel = root / 'kernel'
		alternate = root / 'kernel\n'
		alias = root / 'kernel-link'
		build = root / 'module-build'
		for tree in (kernel, alternate):
			tree.mkdir()
			(tree / 'Makefile').write_text('modules:\n\t@echo ran >> "$(M)/builds"\n')
		command = ['make', '-C', str(ROOT / 'host/module'), 'KDIR=' + str(alias),
		           'BUILD_DIR=' + str(build)]
		record = build / 'kernel-build-path'
		module = build / 'ape_linux_host.ko'
		builds = build / 'builds'
		alias.symlink_to(kernel, target_is_directory=True)
		subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
		assert record.read_bytes() == os.fsencode(kernel) + b'\n'
		module.write_bytes(b'old module')

		# Same context must skip invalidation.
		subprocess.run(command + ['RM=false'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
		assert module.read_bytes() == b'old module'
		assert builds.read_text().splitlines() == ['ran', 'ran']

		alias.unlink()
		alias.symlink_to(alternate, target_is_directory=True)
		failed = subprocess.run(command + ['RM=false'], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		assert failed.returncode != 0, failed.stdout
		assert module.read_bytes() == b'old module'
		assert record.read_bytes() == os.fsencode(kernel) + b'\n'
		assert builds.read_text().splitlines() == ['ran', 'ran']

		bin_dir = root / 'bin'
		bin_dir.mkdir()
		mv = bin_dir / 'mv'
		mv.write_text('#!/bin/sh\nexit 1\n')
		mv.chmod(0o755)
		env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'])
		failed = subprocess.run(command, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		assert failed.returncode != 0, failed.stdout
		assert not module.exists()
		assert record.read_bytes() == os.fsencode(kernel) + b'\n'
		assert not list(build.glob('kernel-build-path.*'))
		assert builds.read_text().splitlines() == ['ran', 'ran']

		subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
		assert record.read_bytes() == os.fsencode(alternate) + b'\n'
		assert builds.read_text().splitlines() == ['ran', 'ran', 'ran']
	print('Host kernel build-tree identity and failed invalidation: passed')


def wait_for_marker(marker):
	deadline = time.monotonic() + 10
	while not marker.exists() and time.monotonic() < deadline:
		time.sleep(0.02)
	assert marker.exists(), marker


def check_host_build_transaction():
	"""Keep staging, identity, compilation and clean inside the output lock."""
	with tempfile.TemporaryDirectory(prefix='ape-kbuild-transaction-') as directory:
		root = Path(directory)
		kernel_a = root / 'kernel-a'
		kernel_b = root / 'kernel-b'
		output = root / 'output'
		output_alias = root / 'output-alias'
		output_alias.symlink_to(output, target_is_directory=True)
		bin_dir = root / 'bin'
		bin_dir.mkdir()
		for kernel in (kernel_a, kernel_b):
			kernel.mkdir()
		(kernel_a / 'Makefile').write_text(
			'modules:\n'
			'\t@touch "$(M)/started"; \\\n'
			'\twhile test ! -f "$(M)/release"; do sleep 0.02; done; \\\n'
			'\tprintf A > "$(M)/ape_linux_host.ko"\n')
		(kernel_b / 'Makefile').write_text('modules:\n\t@printf B > "$(M)/ape_linux_host.ko"\n')
		flock = bin_dir / 'flock'
		flock.write_text('#!/bin/sh\ntouch "$LOCK_ATTEMPT"\nexec "$REAL_FLOCK" "$@"\n')
		flock.chmod(0o755)
		env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
		           REAL_FLOCK=shutil.which('flock'), LOCK_ATTEMPT=str(root / 'waiting'))
		command = ['make', '-C', str(ROOT / 'host/module')]
		marker = output / 'started'
		release = output / 'release'
		record = output / 'kernel-build-path'
		module = output / 'ape_linux_host.ko'
		waiting = root / 'waiting'
		lock = root / '.output.build.lock'

		subprocess.run(command + ['-n', 'BUILD_DIR=' + str(output)], stdout=subprocess.PIPE,
		               stderr=subprocess.PIPE, check=True)
		assert not output.exists() and not lock.exists()

		for second in ('build', 'clean'):
			if release.exists():
				release.unlink()
				marker.unlink()
				waiting.unlink()
			first = subprocess.Popen(command + ['KDIR=' + str(kernel_a), 'BUILD_DIR=' + str(output)],
			                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			follower = None
			try:
				wait_for_marker(marker)
				options = ['KDIR=' + str(kernel_b)] if second == 'build' else ['clean']
				follower = subprocess.Popen(command + ['BUILD_DIR=' + str(output_alias)] + options,
				                            env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
				wait_for_marker(waiting)
				assert follower.poll() is None
				assert record.read_bytes() == os.fsencode(kernel_a) + b'\n'
				assert (output / 'Kbuild').is_symlink()
			finally:
				release.touch()
				first_log = first.communicate(timeout=10)
				if follower is not None:
					follower_log = follower.communicate(timeout=10)
			assert first.returncode == follower.returncode == 0, (first_log, follower_log)
			if second == 'build':
				assert record.read_bytes() == os.fsencode(kernel_b) + b'\n'
				assert module.read_bytes() == b'B'
			else:
				assert not output.exists() and lock.exists()

		# Retarget KDIR precisely when the context record is published.
		kernel_alias = root / 'kernel-link'
		kernel_alias.symlink_to(kernel_a, target_is_directory=True)
		staged = root / 'retarget'
		(kernel_a / 'Makefile').write_text('modules:\n\t@printf A > "$(M)/ape_linux_host.ko"\n')
		mv = bin_dir / 'mv'
		mv.write_text('#!/bin/sh\nset -e\n"$REAL_MV" "$@"\nln -sfn -- "$NEW_KERNEL" "$KERNEL_ALIAS"\n')
		mv.chmod(0o755)
		# The instrumented flock is only needed for the contention scenarios.
		flock.unlink()
		retarget_env = dict(env, REAL_MV=shutil.which('mv'), NEW_KERNEL=str(kernel_b),
		                    KERNEL_ALIAS=str(kernel_alias))
		subprocess.run(command + ['BUILD_DIR=' + str(staged), 'KDIR=' + str(kernel_alias)],
		               env=retarget_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
		               check=True, timeout=10)
		assert kernel_alias.resolve() == kernel_b
		assert (staged / 'kernel-build-path').read_bytes() == os.fsencode(kernel_a) + b'\n'
		assert (staged / 'ape_linux_host.ko').read_bytes() == b'A'
	print('Host module build and clean serialization and pinned KDIR: passed')


def check_unfs3_clean_lock():
	"""Make both UNFS3 entry points contend on the lock beside the output."""
	with tempfile.TemporaryDirectory(prefix='ape-unfs3-clean-') as directory:
		root = Path(directory)
		output = root / 'output'
		output.mkdir()
		(output / '.tuxonape-build-output').write_text('unfs3\n')
		artifact = output / 'artifact'
		artifact.touch()
		alias = root / 'output-alias'
		alias.symlink_to(output, target_is_directory=True)
		flock = root / 'flock'
		flock.write_text('#!/bin/sh\ntouch "$LOCK_ATTEMPT"\nexec "$REAL_FLOCK" "$@"\n')
		flock.chmod(0o755)
		env = dict(os.environ, PATH=str(root) + os.pathsep + os.environ['PATH'],
		           REAL_FLOCK=shutil.which('flock'), UNFS3_OUT=str(alias),
		           UNFS3_SRC=str(root / 'missing-source'))
		lock = root / '.output.build.lock'
		build = ['sh', str(ROOT / 'host/unfs3/build.sh')]
		clean = ['make', '-C', str(ROOT), 'unfs3-clean']
		for command, succeeds in ((build, False), (clean, True)):
			waiting = root / ('waiting-' + ('clean' if succeeds else 'build'))
			with lock.open('w') as held:
				fcntl.flock(held, fcntl.LOCK_EX)
				process = subprocess.Popen(command, env=dict(env, LOCK_ATTEMPT=str(waiting)),
				                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
				wait_for_marker(waiting)
				assert process.poll() is None and artifact.exists()
			log = process.communicate(timeout=10)
			assert (process.returncode == 0) == succeeds, log
		assert not output.exists() and lock.exists()
	print('UNFS3 build and clean share a persistent output lock: passed')


def check_build_output_ownership():
	"""Source aliases and unrelated output directories must survive cleanup."""
	with tempfile.TemporaryDirectory(prefix='ape-output-ownership-') as directory:
		root = Path(directory)
		source = root / 'source'
		source.mkdir()
		sentinel = source / 'keep'
		sentinel.write_text('source')
		(source / 'Makefile').write_text('modules:\n\t@false\n')
		alias = root / 'alias'
		alias.symlink_to(source, target_is_directory=True)
		module = ['make', '-C', str(ROOT / 'host/module'), 'BUILD_DIR=' + str(alias)]
		unfs3 = ['sh', str(ROOT / 'host/unfs3/build.sh')]
		env = dict(os.environ, UNFS3_OUT=str(alias), UNFS3_SRC=str(source))
		cases = [
			(module + ['KDIR=' + str(source), 'clean'], env, 'overlaps source'),
			(module + ['KDIR=' + str(source)], env, 'overlaps source'),
			(unfs3 + ['--clean'], env, 'overlaps source'),
			(unfs3, env, 'overlaps source'),
			(module + ['clean'], env, 'dedicated empty directory'),
			(['make', '-C', str(ROOT), 'unfs3-clean'],
			 dict(env, UNFS3_SRC=str(root / 'other')), 'dedicated empty directory'),
		]
		for command, environment, message in cases:
			result = subprocess.run(command, env=environment, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
			assert result.returncode != 0 and message in result.stderr, result
			assert sentinel.read_text() == 'source' and alias.resolve() == source
			assert not (source / '.tuxonape-build-output').exists()

		owner = source / '.tuxonape-build-output'
		for contents in ('unfs3\n', 'module\n'):
			owner.write_text(contents)
			command = module + ['clean'] if contents.startswith('unfs3') else unfs3 + ['--clean']
			result = subprocess.run(command, env=dict(env, UNFS3_SRC=str(root / 'other')),
			                        stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
			assert result.returncode != 0 and 'dedicated empty directory' in result.stderr, result
			assert sentinel.read_text() == 'source'
		owner.unlink()
		marker = root / 'marker'
		marker.write_text('module\n')
		owner.symlink_to(marker)
		result = subprocess.run(module + ['clean'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
		assert result.returncode != 0 and 'dedicated empty directory' in result.stderr, result
		assert sentinel.read_text() == 'source'

		# Standalone tool clean targets remove generated files, even in a shared directory.
		for component, artifact in (('host/tools', 'apectl'), ('guest/dtb', 'tegra210-ape.dtb'),
		                            ('guest/monitor', 'monitor.bin'), ('diagnostic', 'initramfs.cpio')):
			(source / artifact).touch()
			subprocess.run(['make', '-C', str(ROOT / component), 'BUILD_DIR=' + str(source), 'clean'],
			               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
			assert sentinel.read_text() == 'source' and not (source / artifact).exists()

		# Use a disposable checkout fixture for the top-level fixed output paths.
		checkout = root / 'checkout'
		(checkout / 'scripts/lib').mkdir(parents=True)
		shutil.copy(ROOT / 'Makefile', checkout)
		shutil.copy(ROOT / 'scripts/checkout-path.mk', checkout / 'scripts')
		for helper in ('checkout-path.sh', 'build-output.sh'):
			shutil.copy(ROOT / 'scripts/lib' / helper, checkout / 'scripts/lib')
		(checkout / 'build').symlink_to(source, target_is_directory=True)
		manifest = source / 'ape-image-manifest.txt'
		manifest.write_text('other manifest')
		for target in ('docs-clean', 'kernel-distclean', 'buildroot-distclean', 'manifest-clean'):
			result = subprocess.run(['make', '-C', str(checkout), target], stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
			assert result.returncode != 0 and 'refusing redirected build path' in result.stderr, result
			assert sentinel.read_text() == 'source' and manifest.read_text() == 'other manifest'
	print('Build output ownership, source aliases and bounded cleanup: passed')


def check_top_level_clean():
	"""Exercise the actual clean recipes without touching local artifacts."""
	with tempfile.TemporaryDirectory(prefix='ape-clean-') as directory:
		checkout = Path(directory)
		copy_checkout_guard(checkout)
		for name in ('Makefile', 'host/module/Makefile', 'host/tools/Makefile',
		             'host/unfs3/build.sh', 'host/unfs3/version.env', 'guest/monitor/Makefile',
		             'guest/dtb/Makefile', 'guest/ubuntu/prepare.sh', 'guest/ubuntu/version.env',
		             'diagnostic/Makefile', 'scripts/lib/build-output.sh'):
			destination = checkout / name
			destination.parent.mkdir(parents=True, exist_ok=True)
			shutil.copy2(str(ROOT / name), str(destination))
		launcher = checkout / 'scripts/ape-linux'
		launcher.write_text('#!/bin/sh\nexit 1\n')
		launcher.chmod(0o755)
		bin_dir = checkout / 'bin'
		bin_dir.mkdir()
		sudo = bin_dir / 'sudo'
		sudo.write_text('#!/bin/sh\nshift\nAPE_FIXTURE_ROOT=1 exec "$@"\n')
		sudo.chmod(0o755)
		identity = bin_dir / 'id'
		identity.write_text('#!/bin/sh\nif [ "${APE_FIXTURE_ROOT:-0}" = 1 ]; then echo 0; else echo 1000; fi\n')
		identity.chmod(0o755)
		env = dict(os.environ, PATH=str(bin_dir) + ':' + os.environ['PATH'])
		ubuntu = ('build/ubuntu-rootfs/file', 'build/ape-image-manifest-ubuntu.txt')
		compiled = ('build/linux-6.12/.config', 'build/buildroot/target/file',
		          'build/host/tools/apectl', 'build/guest/nfsroot/rootfs.cpio',
		          'build/docs/html/index.html')
		keep = ('external/linux-6.12/source', 'build/buildroot-downloads/archive',
		        'build/ubuntu-downloads/archive', 'build/ubuntu-rootfs.previous.test/root/file',
		        'build/ubuntu-rootfs-custom/file', 'build/test-results/latest.json')
		for target in ('clean-ubuntu', 'clean', 'distclean'):
			remove = ubuntu if target == 'clean-ubuntu' else ubuntu + compiled
			preserve = keep + compiled if target == 'clean-ubuntu' else keep
			for name in remove + preserve:
				file = checkout / name
				file.parent.mkdir(parents=True, exist_ok=True)
				file.write_text(name)
			subprocess.run(['make', '-j2', target], cwd=directory, env=env, check=True,
			               stdout=subprocess.PIPE)
			assert not (checkout / 'build/ubuntu-rootfs').exists()
			if target != 'clean-ubuntu':
				assert not (checkout / 'build/linux-6.12').exists()
				assert not (checkout / 'build/buildroot').exists()
			for name in remove:
				assert not (checkout / name).exists(), name
			for name in preserve:
				assert (checkout / name).read_text() == name, name
	print('Clean removes the selected outputs and preserves sources, downloads and retained evidence: passed')


def check_nested_output_paths():
	"""Never mutate a redirected child of an otherwise valid output root."""
	with tempfile.TemporaryDirectory(prefix='ape-nested-output-') as directory:
		root = Path(directory)
		other = root / 'other'
		other.mkdir()
		external_probe = other / 'handoff-test.bin'
		external_probe.write_text('other probe')
		output = root / 'output'
		output.mkdir()
		alias = root / 'output-alias'
		alias.symlink_to(output, target_is_directory=True)
		probes = output / 'probes'
		probes.symlink_to(other, target_is_directory=True)
		init = output / 'init'
		init.touch()
		command = ['make', '-C', str(ROOT / 'diagnostic'), 'BUILD_DIR=' + str(alias)]
		for goal in ('clean', 'probes', str(alias / 'probes/handoff-test.bin')):
			result = subprocess.run(command + [goal], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			assert result.returncode != 0 and b'refusing redirected build path' in result.stderr, result
			assert external_probe.read_text() == 'other probe' and init.exists()
		probes.unlink()
		probes.mkdir()
		local_probe = probes / external_probe.name
		local_probe.touch()
		subprocess.run(command + ['clean'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
		assert not local_probe.exists() and not init.exists()
		assert external_probe.read_text() == 'other probe'

		post_build = ['sh', str(ROOT / 'guest/buildroot/post-build.sh'), str(output)]
		etc = output / 'etc'
		etc.symlink_to(other, target_is_directory=True)
		result = subprocess.run(post_build, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		assert result.returncode != 0 and b'refusing redirected build path' in result.stderr, result
		etc.unlink()
		etc.mkdir()
		init_dir = etc / 'init.d'
		init_dir.symlink_to(other, target_is_directory=True)
		result = subprocess.run(post_build, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		assert result.returncode != 0 and b'refusing redirected build path' in result.stderr, result
		init_dir.unlink()
		init_dir.mkdir()
		(init_dir / 'S50dropbear').write_text('DROPBEAR_ARGS="$DROPBEAR_ARGS -R"\n')
		keys = root / 'keys'
		keys.mkdir()
		key_name = 'dropbear_ecdsa_host_key'
		(keys / key_name).write_text('fixture key')
		bin_dir = root / 'bin'
		bin_dir.mkdir()
		placeholder = bin_dir / 'dropbearkey'
		placeholder.write_text('#!/bin/sh\nexit 1\n')
		placeholder.chmod(0o755)
		(etc / 'dropbear').symlink_to(other, target_is_directory=True)
		env = dict(os.environ, PATH=str(bin_dir) + os.pathsep + os.environ['PATH'],
		           APE_DROPBEAR_KEY_DIR=str(keys))
		subprocess.run(post_build, env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
		assert not (etc / 'dropbear').is_symlink()
		assert (etc / 'dropbear' / key_name).read_text() == 'fixture key'
		assert (init_dir / 'S50dropbear').read_text() == ''
		assert list(other.iterdir()) == [external_probe]

		kernel = root / 'kernel'
		kernel.mkdir()
		(kernel / 'Makefile').write_text('modules:\n\t@false\n')
		module_output = root / 'module'
		module_output.mkdir()
		(module_output / '.tuxonape-build-output').write_text('module\n')
		(module_output / '.tmp_versions').symlink_to(other, target_is_directory=True)
		module = ['make', '-C', str(ROOT / 'host/module'), 'BUILD_DIR=' + str(module_output),
		          'KDIR=' + str(kernel)]
		result = subprocess.run(module, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
		assert result.returncode != 0 and b'refusing redirected build path' in result.stderr, result
		assert not (module_output / 'Kbuild').exists()

		unfs_source = root / 'unfs3-source'
		(unfs_source / '.git').mkdir(parents=True)
		unfs_output = root / 'unfs3-output'
		unfs_output.mkdir()
		(unfs_output / '.tuxonape-build-output').write_text('unfs3\n')
		for tool, script in (('pkg-config', 'exit 0'), ('git', 'echo fixture-revision')):
			wrapper = bin_dir / tool
			wrapper.write_text('#!/bin/sh\n' + script + '\n')
			wrapper.chmod(0o755)
		unfs_env = dict(env, UNFS3_SRC=str(unfs_source), UNFS3_OUT=str(unfs_output))
		unfs3 = ['sh', str(ROOT / 'host/unfs3/build.sh')]
		for slot in ('obj/Config', 'install/sbin', 'install/share/man/man7', 'install/share/man/man8'):
			nested = unfs_output / slot
			nested.parent.mkdir(parents=True, exist_ok=True)
			nested.symlink_to(other, target_is_directory=True)
			result = subprocess.run(unfs3, env=unfs_env, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
			assert result.returncode != 0 and b'refusing redirected build path' in result.stderr, result
			assert not (unfs_output / 'source').exists()
			nested.unlink()
		assert external_probe.read_text() == 'other probe'
	print('Nested diagnostic, Buildroot and host build output paths: passed')


def check_checkout_paths():
	"""Exercise every build and deployment wrapper before it can touch resources."""
	scripts = ['scripts/ape-linux', 'guest/image-manifest.sh', 'guest/verify-sources.sh']
	for subdir in ('guest/buildroot', 'guest/kernel', 'guest/ubuntu', 'host/unfs3'):
		scripts.extend(str(p.relative_to(ROOT)) for p in (ROOT / subdir).glob('*.sh'))
	make_dirs = ('.', 'diagnostic', 'guest/dtb', 'guest/monitor', 'host/module', 'host/tools')
	with tempfile.TemporaryDirectory(prefix='ape-checkout-paths-') as directory:
		root = Path(directory)
		sibling = root / 'checkout'
		unusual = (root / 'checkout\n', root / 'checkout with space')
		for checkout in (sibling,) + unusual:
			copy_checkout_guard(checkout)
			for name in [str(Path(d) / 'Makefile') for d in make_dirs] + scripts:
				destination = checkout / name
				destination.parent.mkdir(parents=True, exist_ok=True)
				shutil.copy2(str(ROOT / name), str(destination))
		alias = root / 'clean-alias'
		alias.symlink_to(unusual[0], target_is_directory=True)
		for checkout in unusual + (alias,):
			commands = [['sh', str(checkout / name), 'status'] for name in scripts]
			commands.extend(['make', '-C', str(checkout / d), '-n', '__checkout_probe__'] for d in make_dirs)
			for command in commands:
				result = subprocess.run(command, cwd=directory, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
				assert result.returncode != 0, command
				assert b'checkout paths must not contain whitespace' in result.stderr, (command, result.stderr)
		assert not any((checkout / 'build').exists() for checkout in (sibling,) + unusual)
	print('Build and deployment checkout path guards: passed')


def main():
	check_build_job_policy()
	check_host_kernel_context()
	check_host_build_transaction()
	check_unfs3_clean_lock()
	check_build_output_ownership()
	check_top_level_clean()
	check_nested_output_paths()
	check_checkout_paths()
	text = MAKEFILE.read_text(encoding='utf-8')
	graph = dependency_graph(text)
	profiles = {
		'ubuntu': ({'host', 'monitor', 'dtb', 'kernel', 'ubuntu-rootfs',
		            'ubuntu-manifest', 'fetch-kernel', 'fetch-unfs3'},
		           {'buildroot', 'buildroot-rootfs', 'nfsroot-initramfs', 'fetch-buildroot', 'fetch-ubuntu'}),
		'buildroot': ({'host', 'monitor', 'dtb', 'kernel', 'buildroot-rootfs',
		               'buildroot-manifest', 'nfsroot-initramfs', 'fetch-kernel', 'fetch-buildroot'},
		              {'ubuntu-rootfs', 'fetch-ubuntu'}),
		'all': ({'buildroot', 'ubuntu', 'diagnostic', 'host-test-tools'}, set()),
	}
	for target, (required, forbidden) in profiles.items():
		reachable = closure(graph, target)
		assert not required - reachable, (target, 'missing', required - reachable)
		assert not forbidden & reachable, (target, 'unexpected', forbidden & reachable)
	for target, source in [('kernel-menuconfig', 'fetch-kernel'),
	                       ('kernel-defconfig', 'fetch-kernel'),
	                       ('buildroot-menuconfig', 'fetch-buildroot'),
	                       ('buildroot-defconfig', 'fetch-buildroot')]:
		assert source in closure(graph, target), target
	assert re.search(r'^\.DEFAULT_GOAL\s*:=\s*buildroot$', text, re.M)
	for retired in ('guest', 'rootfs', 'manifest', 'probes', 'test-tools'):
		assert retired not in graph, retired
	for target, dependencies in graph.items():
		assert target not in dependencies, ('self dependency', target)
	metadata = json.loads((ROOT / 'docs/traceability.json').read_text())
	for identifier, fragment in metadata['fragments'].items():
		targets = fragment.get('execution', {}).get('build_targets', [])
		assert set(targets) <= set(graph), (identifier, 'unknown preparation target')
		for target in targets:
			assert 'clean-ubuntu' not in closure(graph, target), identifier

	# Execute the real graph with harmless leaf recipes. Parallel builds must
	# deduplicate shared prerequisites and finish inputs before each manifest.
	leaves = ['host-module', 'host-tools', 'host-test-tools', 'unfs3', 'monitor',
	          'dtb', 'diagnostic-probes', 'diagnostic-rootfs', 'kernel',
	          'buildroot-rootfs', 'ubuntu-rootfs', 'nfsroot-initramfs',
	          'buildroot-manifest', 'ubuntu-manifest', 'fetch-kernel',
	          'fetch-buildroot', 'fetch-unfs3', 'fetch-ubuntu']
	with tempfile.TemporaryDirectory(prefix='ape-make-graph-') as directory:
		path = Path(directory)
		copy_checkout_guard(path)
		recipes = ''.join("\n{}:\n\t@echo {} >> events\n".format(t, t) for t in leaves)
		(path / 'Makefile').write_text(text + recipes)
		for goal in ([], ['all']):
			(path / 'events').unlink() if (path / 'events').exists() else None
			subprocess.run(['make', '-j4'] + goal, cwd=directory,
			               stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=True)
			events = (path / 'events').read_text().splitlines()
			assert len(events) == len(set(events)), events
			for before, after in [('fetch-kernel', 'kernel'),
			                      ('buildroot-rootfs', 'nfsroot-initramfs'),
			                      ('nfsroot-initramfs', 'buildroot-manifest')]:
				assert events.index(before) < events.index(after), events
			if not goal:
				assert 'ubuntu-rootfs' not in events, events
			else:
				assert events.index('ubuntu-rootfs') < events.index('ubuntu-manifest')
	print('Build profiles, automatic fetch dependencies, and parallel preparation: passed')


if __name__ == "__main__":
	main()
