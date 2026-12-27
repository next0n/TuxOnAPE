#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Ensure normal Ubuntu preparation preserves a writable persistent root."""

import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def install_checkout_guard(project):
    library = project / 'scripts/lib'
    library.mkdir(parents=True)
    for name in ('checkout-path.sh', 'build-output.sh'):
        shutil.copy2(str(ROOT / 'scripts/lib' / name), str(library))


class CacheTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ape-ubuntu-cache-')
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.scripts = self.project / 'guest/ubuntu'
        self.scripts.mkdir(parents=True)
        install_checkout_guard(self.project)
        for name in ('prepare.sh', 'version.env'):
            shutil.copy2(str(ROOT / 'guest/ubuntu' / name), str(self.scripts / name))
        fetch = self.scripts / 'fetch.sh'
        fetch.write_text('#!/bin/sh\nexit 0\n')
        fetch.chmod(0o755)
        self.root = self.project / 'build/ubuntu-rootfs'
        (self.root / 'usr/share/tuxonape').mkdir(parents=True)
        self.info = self.root / 'usr/share/tuxonape/build-info'
        self.info.write_text('legacy=fixture\n')
        self.packages = self.info.with_name('packages.manifest')
        self.packages.write_text('systemd\t1\n')
        (self.root / 'user-data').write_text('persistent changes\n')
        self.bindir = self.project / 'bin'
        self.bindir.mkdir()
        sudo = self.bindir / 'sudo'
        sudo.write_text('#!/bin/sh\necho unexpected sudo >&2\nexit 77\n')
        sudo.chmod(0o755)

    def prepare(self, arguments=(), overrides=None):
        env = dict(os.environ, PATH=str(self.bindir) + ':' + os.environ['PATH'],
                   UBUNTU_ROOTFS_OUT=str(self.root),
                   UBUNTU_BASE_DL=str(self.project / 'downloads'))
        env.update(overrides or {})
        return subprocess.run(['sh', str(self.scripts / 'prepare.sh')] + list(arguments), env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True)

    def fingerprint(self):
        hashes = ''.join(hashlib.sha256((self.scripts / name).read_bytes()).hexdigest() + '\n'
                         for name in ('prepare.sh', 'version.env'))
        return hashlib.sha256(hashes.encode()).hexdigest()

    def test_completed_legacy_root_is_preserved_without_sudo(self):
        before = self.info.read_bytes()
        self.assertEqual(self.prepare().returncode, 0)
        self.assertEqual(self.info.read_bytes(), before)
        self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')

    def test_matching_inputs_preserve_changes_on_repeated_preparation(self):
        self.info.write_text('provision_inputs_sha256=' + self.fingerprint() + '\n')
        for _ in range(2):
            self.assertEqual(self.prepare().returncode, 0)
            self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')

    def test_symlink_to_newline_destination_cannot_select_sibling(self):
        target = self.root.with_name(self.root.name + '\n')
        target.mkdir()
        (target / 'user-data').write_text('separate tree\n')
        alias = self.root.with_name(self.root.name + '-alias')
        alias.symlink_to(target, target_is_directory=True)
        result = self.prepare(overrides={'UBUNTU_ROOTFS_OUT': str(alias)})
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('output path containing a newline', result.stderr)
        self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')
        self.assertEqual((target / 'user-data').read_text(), 'separate tree\n')
        self.assertFalse((self.root.parent / '.ubuntu-rootfs.lock').exists())

    def test_changed_inputs_reuse_the_completed_root_without_fetching(self):
        self.info.write_text('provision_inputs_sha256=' + '0' * 64 + '\n')
        (self.scripts / 'fetch.sh').write_text('#!/bin/sh\nexit 89\n')
        self.assertEqual(self.prepare().returncode, 0)
        self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')

    def test_clean_refuses_active_guest_uncertain_mounts_and_aliases(self):
        launcher = self.project / 'scripts/ape-linux'
        launcher.write_text('#!/bin/sh\nexit "${SERVICE_STATUS:-1}"\n')
        launcher.chmod(0o755)
        python = self.bindir / 'python3'
        python.write_text('#!/bin/sh\nexit "${MOUNT_STATUS:-3}"\n')
        python.chmod(0o755)
        for overrides, message in (
            ({'SERVICE_STATUS': '0'}, 'Stop the APE Service'),
            ({'MOUNT_STATUS': '0'}, 'Mounts remain'),
            ({'MOUNT_STATUS': '2'}, 'Mount state uncertain'),
        ):
            result = self.prepare(('--clean',), overrides)
            self.assertEqual(result.returncode, 1)
            self.assertIn(message, result.stderr)
            self.assertTrue((self.root / 'user-data').is_file())
        custom = self.root.with_name('ubuntu-rootfs-custom')
        self.root.rename(custom)
        self.root.symlink_to(custom, target_is_directory=True)
        result = self.prepare(('--clean',))
        self.assertEqual(result.returncode, 1)
        self.assertIn('refusing redirected build path', result.stderr)
        self.assertTrue((custom / 'user-data').is_file())

    def test_missing_package_manifest_retries_provisioning(self):
        (self.bindir / 'id').write_text('#!/bin/sh\necho 1000\n')
        (self.bindir / 'id').chmod(0o755)
        self.packages.unlink()
        for directory_marker in (False, True):
            with self.subTest(directory_marker=directory_marker):
                if directory_marker:
                    self.packages.mkdir()
                result = self.prepare()
                self.assertEqual(result.returncode, 77)
                self.assertIn('provisioning is incomplete', result.stdout)
                self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')

    def test_mount_inspection_accepts_namespace_handles(self):
        source = (self.scripts / 'prepare.sh').read_text()
        body = source.split("<<'PYTHON'\n", 1)[1].split('\nPYTHON', 1)[0]
        body = body.replace('"/proc/self/mountinfo"', 'sys.argv[3]')
        mountinfo = self.project / 'mountinfo'
        target = self.project / 'stage'
        mountinfo.write_text(
            '633 607 0:3 mnt:[4026532979] /run/snapd/ns/cups.mnt rw - nsfs nsfs rw\n'
            '42 1 0:1 / {}/dev rw - devtmpfs udev rw\n'.format(target))
        command = ['python3', '-c', body, str(target), 'tree', str(mountinfo)]
        self.assertEqual(subprocess.call(command), 0)
        invalid = mountinfo.read_text().replace(' - nsfs nsfs ', ' - tmpfs tmpfs ')
        mountinfo.write_text(invalid)
        self.assertEqual(subprocess.run(command, stderr=subprocess.PIPE).returncode, 2)

    def test_publication_retains_incomplete_tree(self):
        source = (self.scripts / 'prepare.sh').read_text()
        publication = source[source.rindex('detach_staging_mounts\n'):]
        stage = self.project / 'stage'
        stage.mkdir()
        (stage / 'new').write_text('published')
        command = ['sh', '-ec', 'require_unmounted() { :; }\n'
                   'detach_staging_mounts() { :; }\n' + publication]
        output = subprocess.check_output(command, stderr=subprocess.STDOUT, env=dict(
            os.environ, stage=str(stage), output_dir=str(self.root), backup=''))
        self.assertEqual((self.root / 'new').read_text(), 'published')
        backups = list(self.root.parent.glob(self.root.name + '.previous.*/root/user-data'))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_text(), 'persistent changes\n')
        self.assertIn(b'previous tree retained', output)

    def cleanup_functions(self):
        source = (self.scripts / 'prepare.sh').read_text()
        mounts = source.index('mount_present()')
        clean_entry = source.index('if [ "$operation" = clean ]; then', mounts)
        return source[mounts:clean_entry] + source[
            source.index('detach_staging_mounts()'):source.index('trap cleanup EXIT')]

    def test_cleanup_preserves_mounted_stage_and_restores_previous_root(self):
        functions = self.cleanup_functions()
        stage = self.project / 'stage'
        stage.mkdir()
        (stage / 'still-mounted').write_text('preserve')
        backup = self.project / 'backup'
        backup.mkdir()
        self.root.rename(backup / 'root')
        fixture = functions + (
            '\numount() { return 1; }\n'
            'mount_present() { [ "$2" = tree ] || [ "$1" = "$stage/dev" ] || return 3; }\n'
            'verified_archive=; false; cleanup\n'
        )
        result = subprocess.run(['sh', '-c', fixture], env=dict(
            os.environ, stage=str(stage), backup=str(backup),
            output_dir=str(self.root)), stderr=subprocess.PIPE,
            universal_newlines=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('leaving the tree intact', result.stderr)
        self.assertTrue((stage / 'still-mounted').is_file())
        self.assertEqual((self.root / 'user-data').read_text(), 'persistent changes\n')

    def test_interruption_after_mount_is_detected_before_recursive_cleanup(self):
        functions = self.cleanup_functions()
        fixture = functions + """
mount_present() {
    [ -e "$stage/mount-acquired" ] || return 3
    [ "$2" = tree ] || [ "$1" = "$stage/dev" ] || return 3
}
umount() {
    [ "$1" = "$stage/dev" ]
    kill -TERM "$$"
    rm "$stage/mount-acquired"
    printf 'detached\n'
}
trap cleanup EXIT
trap 'exit 143' TERM
: > "$stage/mount-acquired"
kill -TERM "$$"
exit 99
"""
        stage = self.project / 'interrupted stage'
        stage.mkdir()
        result = subprocess.run(['sh', '-c', fixture], env=dict(
            os.environ, stage=str(stage), backup='', verified_archive='',
            output_dir=str(self.root)), stdout=subprocess.PIPE,
            stderr=subprocess.PIPE, universal_newlines=True)
        self.assertEqual(result.returncode, 143)
        self.assertEqual(result.stdout, 'detached\n')
        self.assertFalse(stage.exists())

    def test_uncertain_or_unrecognized_mounts_preserve_staging_tree(self):
        functions = self.cleanup_functions()
        for inspection in (0, 1, 2):
            with self.subTest(inspection=inspection):
                stage = self.project / ('stage-' + str(inspection))
                stage.mkdir()
                fixture = functions + """
mount_present() { [ "$2" != exact ] || return 3; return "$inspection"; }
cleanup
"""
                result = subprocess.run(['sh', '-c', fixture], env=dict(
                    os.environ, stage=str(stage), backup='', verified_archive='',
                    inspection=str(inspection), output_dir=str(self.root)),
                    stderr=subprocess.PIPE, universal_newlines=True)
                self.assertEqual(result.returncode, 1)
                self.assertTrue(stage.is_dir())

    def test_package_query_failure_cannot_publish_partial_manifest(self):
        source = (self.scripts / 'prepare.sh').read_text()
        function = source[source.index('write_package_manifest()'):
                          source.index('write_package_manifest || exit 1')]
        stage = self.project / 'manifest-stage'
        manifest = stage / 'usr/share/tuxonape/packages.manifest'
        manifest.parent.mkdir(parents=True)
        for status in (7, 0):
            with self.subTest(status=status):
                # The stub writes a partial list even on failure.
                stub = 'chroot() { printf "zeta\\t1\\nalpha\\t2\\n"; return %d; }' % status
                result = subprocess.run(['sh', '-c', function + stub + '\nwrite_package_manifest'],
                                        env=dict(os.environ, stage=str(stage)),
                                        stderr=subprocess.PIPE, universal_newlines=True)
                if status:
                    self.assertNotEqual(result.returncode, 0)
                    self.assertFalse(manifest.exists())
                else:
                    self.assertEqual(result.returncode, 0)
                    self.assertEqual(manifest.read_text(), 'alpha\t2\nzeta\t1\n')
                self.assertFalse(manifest.with_name('packages.manifest.unsorted').exists())

    def test_provisioning_keeps_selected_paths_across_sudo(self):
        custom = self.project / 'build/ubuntu-rootfs-custom'
        self.packages.unlink()
        self.root.rename(custom)
        fake_id = self.bindir / 'id'
        fake_id.write_text('#!/bin/sh\necho 1000\n')
        fake_id.chmod(0o755)
        sudo = self.bindir / 'sudo'
        sudo.write_text('#!/bin/sh\nprintf "%s\\n" "$@" > "$SUDO_ARGS"\nexit 77\n')
        arguments = self.project / 'sudo-arguments'
        download = self.project / 'downloads'
        result = self.prepare(overrides={'UBUNTU_ROOTFS_OUT': str(custom),
                             'UBUNTU_BASE_DL': str(download), 'SUDO_ARGS': str(arguments)})
        self.assertEqual(result.returncode, 77)
        self.assertIn('UBUNTU_ROOTFS_OUT=' + str(custom), arguments.read_text())
        self.assertIn('UBUNTU_BASE_DL=' + str(download), arguments.read_text())
        self.assertEqual((custom / 'user-data').read_text(), 'persistent changes\n')


class DownloadTest(unittest.TestCase):
    def test_cached_downloads_are_reused_and_corrupt_archive_is_preserved(self):
        with tempfile.TemporaryDirectory(prefix='ape-ubuntu-fetch-') as directory:
            project = Path(directory)
            install_checkout_guard(project)
            scripts = project / 'guest/ubuntu'
            scripts.mkdir(parents=True)
            shutil.copy2(str(ROOT / 'guest/ubuntu/fetch.sh'), str(scripts))
            origin = project / 'origin'
            origin.mkdir()
            name = 'ubuntu-base-fixture-base-armhf.tar.gz'
            content = b'archive fixture\n'
            digest = hashlib.sha256(content).hexdigest()
            (origin / name).write_bytes(content)
            (origin / 'SHA256SUMS').write_text(digest + ' *' + name + '\n')
            (origin / 'SHA256SUMS.gpg').write_text('signature fixture\n')
            (scripts / 'version.env').write_text(
                'UBUNTU_BASE_VERSION=fixture\nUBUNTU_BASE_ARCH=armhf\n'
                'UBUNTU_BASE_SERIES=noble\nUBUNTU_BASE_SHA256=' + digest + '\n')
            bindir = project / 'bin'
            bindir.mkdir()
            curl = bindir / 'curl'
            curl.write_text('''#!/bin/sh
set -eu
while [ "$#" -gt 0 ]; do
    case "$1" in
    -o) output=$2; shift 2 ;;
    *) url=$1; shift ;;
    esac
done
cp "$ORIGIN/${url##*/}" "$output"
printf '%s\\n' "$url" >> "$FETCH_LOG"
''')
            gpg = bindir / 'gpgv'
            gpg.write_text('#!/bin/sh\nexit 0\n')
            curl.chmod(0o755)
            gpg.chmod(0o755)
            keyring = project / 'keyring'
            keyring.touch()
            log = project / 'fetch-log'
            env = dict(os.environ, PATH=str(bindir) + ':' + os.environ['PATH'],
                       ORIGIN=str(origin), FETCH_LOG=str(log), UBUNTU_ARCHIVE_KEYRING=str(keyring),
                       UBUNTU_BASE_DL=str(project / 'build/ubuntu-downloads'))
            command = ['sh', str(scripts / 'fetch.sh')]
            for _ in range(2):
                result = subprocess.run(command, env=env, stdout=subprocess.PIPE,
                                        stderr=subprocess.PIPE)
                self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(len(log.read_text().splitlines()), 3)
            archive = project / 'build/ubuntu-downloads' / name
            archive.write_bytes(b'preserve invalid cached input\n')
            result = subprocess.run(command, env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
            self.assertNotEqual(result.returncode, 0)
            self.assertEqual(archive.read_bytes(), b'preserve invalid cached input\n')
            self.assertEqual(len(log.read_text().splitlines()), 3)


if __name__ == '__main__':
    unittest.main()
