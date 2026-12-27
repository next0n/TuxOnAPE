#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise pinned-source reuse and preservation with local Git repositories."""

from pathlib import Path
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class FetchTest(unittest.TestCase):
    def environment(self):
        env = dict(os.environ, project_dir=str(self.project))
        for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                     'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
            env.pop(name, None)
        return env

    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix='ape-fetch-test-')
        self.addCleanup(self.temporary.cleanup)
        self.project = Path(self.temporary.name)
        self.origin = self.project / 'origin'
        self.origin.mkdir()
        self.git('init', str(self.origin))
        self.git('-C', str(self.origin), 'checkout', '-b', 'pinned')
        (self.origin / 'payload').write_text('original\n')
        (self.origin / 'Makefile').write_text('all:\n\t@true\n')
        self.git('-C', str(self.origin), 'add', 'payload', 'Makefile')
        self.git('-C', str(self.origin), '-c', 'user.name=Test',
                 '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture')
        self.commit = self.git('-C', str(self.origin), 'rev-parse', 'HEAD').strip()
        self.source = self.project / 'checkout'

    def git(self, *args):
        return subprocess.check_output(['git'] + list(args), stderr=subprocess.DEVNULL,
                                       universal_newlines=True, env=self.environment())

    def command(self, policy='clean'):
        return ['sh', '-c', '. "$1"; ensure_pinned_source fixture "$2" "$3" pinned "$4" "$5"',
                'fetch-test', str(ROOT / 'scripts/lib/pinned-source.sh'),
                str(self.source), str(self.origin), self.commit, policy]

    def fetch(self, policy='clean'):
        env = self.environment()
        return subprocess.run(self.command(policy), env=env, stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True)

    def test_repeat_and_local_changes_are_preserved(self):
        self.assertEqual(self.fetch().returncode, 0)
        inode = self.source.stat().st_ino
        self.assertEqual(self.fetch().returncode, 0)
        self.assertEqual(self.source.stat().st_ino, inode)
        (self.source / 'payload').write_text('user edits\n')
        (self.source / 'user-file').write_text('keep me\n')
        self.assertNotEqual(self.fetch().returncode, 0)
        self.assertEqual((self.source / 'payload').read_text(), 'user edits\n')
        self.assertEqual((self.source / 'user-file').read_text(), 'keep me\n')

    def test_wrong_revision_is_not_replaced(self):
        self.assertEqual(self.fetch().returncode, 0)
        self.commit = '0' * 40
        self.assertNotEqual(self.fetch().returncode, 0)
        self.assertEqual((self.source / 'payload').read_text(), 'original\n')

    def test_concurrent_fetches_share_one_destination(self):
        env = self.environment()
        processes = [subprocess.Popen(self.command(), env=env, stdout=subprocess.PIPE,
                                      stderr=subprocess.PIPE) for _ in range(2)]
        for process in processes:
            output = process.communicate()
            self.assertEqual(process.returncode, 0, output)
        self.assertEqual(self.git('-C', str(self.source), 'rev-parse', 'HEAD').strip(), self.commit)

    def kernel_fixture(self):
        scripts = self.project / 'guest/kernel'
        (scripts / 'patches').mkdir(parents=True)
        (scripts / 'patches/0001-fixture.patch').write_text(
            'diff --git a/payload b/payload\n--- a/payload\n+++ b/payload\n'
            '@@ -1 +1 @@\n-original\n+tracked change\n')
        shutil.copy2(str(ROOT / 'guest/kernel/apply-patches.sh'), str(scripts))
        library = self.project / 'scripts/lib'
        library.mkdir(parents=True, exist_ok=True)
        shutil.copy2(str(ROOT / 'scripts/lib/checkout-path.sh'), str(library))

    def test_kernel_validation_does_not_apply_new_patches(self):
        self.kernel_fixture()
        self.assertEqual(self.fetch('clean').returncode, 0)
        result = self.fetch('patched')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(self.git('-C', str(self.source), 'status', '--porcelain'), '')
        self.assertEqual((self.source / 'payload').read_text(), 'original\n')

    def test_new_kernel_is_patched_before_publication_and_reused(self):
        self.kernel_fixture()
        for _ in range(2):
            result = self.fetch('patched')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((self.source / 'payload').read_text(), 'tracked change\n')

    def test_kernel_offset_hunks_do_not_leave_backup_files(self):
        self.kernel_fixture()
        (self.origin / 'offset-payload').write_text('start\noriginal\nend\n')
        self.git('-C', str(self.origin), 'add', 'offset-payload')
        self.git('-C', str(self.origin), '-c', 'user.name=Test',
                 '-c', 'user.email=test@example.invalid', 'commit', '-m', 'offset fixture')
        self.commit = self.git('-C', str(self.origin), 'rev-parse', 'HEAD').strip()
        (self.project / 'guest/kernel/patches/0002-offset.patch').write_text(
            'diff --git a/offset-payload b/offset-payload\n'
            '--- a/offset-payload\n+++ b/offset-payload\n'
            '@@ -2,3 +2,3 @@\n start\n-original\n+offset change\n end\n')
        for _ in range(2):
            result = self.fetch('patched')
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertEqual((self.source / 'offset-payload').read_text(),
                             'start\noffset change\nend\n')
        self.assertEqual(list(self.source.rglob('*.orig')), [])
        self.assertEqual(list(self.source.rglob('*.rej')), [])

    def test_kernel_partial_series_resumes_without_changing_real_index(self):
        self.kernel_fixture()
        self.assertEqual(self.fetch('patched').returncode, 0)
        before = self.git('-C', str(self.source), 'ls-files', '--stage')
        (self.project / 'guest/kernel/patches/0002-next.patch').write_text(
            'diff --git a/payload b/payload\n--- a/payload\n+++ b/payload\n'
            '@@ -1 +1 @@\n-tracked change\n+next change\n')
        result = self.fetch('patched')
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual((self.source / 'payload').read_text(), 'tracked change\n')
        subprocess.run([str(self.project / 'guest/kernel/apply-patches.sh'),
                        str(self.source)], env=self.environment(), check=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual((self.source / 'payload').read_text(), 'next change\n')
        self.assertEqual(self.git('-C', str(self.source), 'ls-files', '--stage'), before)
        self.assertEqual(self.fetch('patched').returncode, 0)

    def test_invalid_kernel_series_is_not_published(self):
        self.kernel_fixture()
        patch = self.project / 'guest/kernel/patches/0001-fixture.patch'
        patch.write_text(patch.read_text().replace('-original\n', '-missing\n'))
        result = self.fetch('patched')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('0001-fixture.patch', result.stderr)
        self.assertFalse(self.source.exists())
        self.assertEqual(list(self.project.glob('checkout.fetch.*')), [])

    def test_kernel_local_edits_are_preserved(self):
        self.kernel_fixture()
        self.assertEqual(self.fetch('patched').returncode, 0)
        (self.source / 'payload').write_text('user edits\n')
        result = self.fetch('patched')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('preserving', result.stderr)
        self.assertEqual((self.source / 'payload').read_text(), 'user edits\n')


if __name__ == '__main__':
    unittest.main()
