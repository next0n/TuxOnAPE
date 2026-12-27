#!/usr/bin/env python3
# SPDX-License-Identifier: BSD-3-Clause
"""Exercise the real kernel patch series on fresh pinned-source files."""

import os
from pathlib import Path
import subprocess
import tempfile


ROOT = Path(__file__).resolve().parents[1]


def main():
    kernel = Path(os.environ.get('KERNEL_SRC', str(ROOT / 'external/linux-6.12')))
    patches = sorted((ROOT / 'guest/kernel/patches').glob('*.patch'))
    # Only materialize patch inputs, rather than copying a full Linux tree.
    # Read committed contents, never the existing patched working files.
    paths = {'Makefile', '.gitignore'}
    for patch in patches:
        paths.update(line[6:] for line in patch.read_text().splitlines()
                     if line.startswith('--- a/'))
    env = os.environ.copy()
    for name in ('GIT_DIR', 'GIT_WORK_TREE', 'GIT_INDEX_FILE', 'GIT_COMMON_DIR',
                 'GIT_OBJECT_DIRECTORY', 'GIT_ALTERNATE_OBJECT_DIRECTORIES'):
        env.pop(name, None)
    with tempfile.TemporaryDirectory(prefix='ape-kernel-patches-') as directory:
        source = Path(directory)
        for path in sorted(paths):
            result = subprocess.run(['git', '-C', str(kernel), 'show', 'HEAD:' + path],
                                    env=env, stdout=subprocess.PIPE,
                                    stderr=subprocess.PIPE)
            if result.returncode:
                # A file added by an earlier patch is absent from upstream.
                continue
            target = source / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(result.stdout)
        assert (source / 'Makefile').is_file(), 'pinned kernel source is unavailable'
        for arguments in (['init'], ['add', '.'],
                          ['-c', 'user.name=Test', '-c', 'user.email=test@example.invalid',
                           'commit', '-qm', 'Pinned patch inputs']):
            subprocess.run(['git', '-C', str(source)] + arguments, env=env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        index_before = (source / '.git/index').read_bytes()
        helper = str(ROOT / 'guest/kernel/apply-patches.sh')
        for options in (['--check'], [], ['--check'], [], ['--check']):
            subprocess.run([helper, str(source)] + options, env=env, check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        assert (source / '.git/index').read_bytes() == index_before
        assert not list(source.rglob('*.orig')), 'unexpected patch backups'
        assert not list(source.rglob('*.rej')), 'unexpected patch rejects'
    print('Complete kernel series: fresh application, exact validation, and reuse passed')


if __name__ == '__main__':
    main()
