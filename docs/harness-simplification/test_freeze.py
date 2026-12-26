# SPDX-License-Identifier: GPL-3.0-or-later
"""Negative tests of freeze.py on small made repositories: python3 -I docs/harness-simplification/test_freeze.py"""
import contextlib
import importlib.util
import io
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

sys.dont_write_bytecode = True      # this directory is not a build directory
SPEC = importlib.util.spec_from_file_location('freeze', Path(__file__).with_name('freeze.py'))
freeze = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(freeze)
ENV = ['-c', 'user.name=t', '-c', 'user.email=t@localhost', '-c', 'commit.gpgsign=false']

# Stands in for the index's script: it needs a github.com address answered from the mirrors, and makes both trees.
PREPARE = '''#!/bin/bash
set -euo pipefail
index=$(cd "$(dirname "$0")" && pwd)
mkdir "$1"; cd "$1"
read -r repo sha < "$index/station-pins.txt"
git init -q station; git -C station fetch -q "https://github.com/Alex-Pennington/$repo.git" "$sha"
git -C station checkout -q FETCH_HEAD
mkdir station-core; cp -a station station-core/P
%s
''' + ''.join(freeze.RECEIPT_STEPS)


class Freeze(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.mirrors, self.index = self.tmp/'mirrors', self.tmp/'index'
        self.index.mkdir()
        self.sha = self.repo('mARScom-station')
        bases = {name: self.repo(name) for name in ('greybeard-ale-public', 'phoenix_nest_mars')}
        self.addCleanup(setattr, freeze, 'BASES', freeze.BASES)
        freeze.BASES = bases
        (self.index/'station-pins.txt').write_text(f'mARScom-station {self.sha}\n')
        (self.index/'station-files.txt').write_text('station tools/harness.py tools/harness.py\n')
        for name in ('station-tree.py', 'check-candidate.py', 'test-candidate.py'):
            (self.index/name).write_text('')
        self.script()

    def script(self, extra=''):
        (self.index/'prepare-suite.sh').write_text(PREPARE % extra)

    def repo(self, name):
        path = self.mirrors/f'{name}.git'
        path.mkdir(parents=True)
        run = lambda *a: subprocess.run(['git', '-C', path, *ENV, *a], check=True, capture_output=True, text=True).stdout
        run('init', '-q')
        (path/'tools').mkdir()
        (path/'tools/harness.py').write_text('print("plan")\n')
        run('add', '.')
        run('commit', '-qm', name)
        return run('rev-parse', 'HEAD').strip()

    def call(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = freeze.main([str(a) for a in args])
        return rc, out.getvalue()

    def assemble(self, *args):
        return self.call('assemble', self.index, self.mirrors, self.tmp/'work', *args)

    def test_two_equal_offline_assemblies_pass(self):
        rc, out = self.assemble()
        self.assertEqual(rc, 0, out)
        doc = json.loads((self.tmp/'work/manifest.json').read_text())
        self.assertEqual(doc['receipt'], 'matched')
        self.assertEqual(doc['files']['station']['tools/harness.py'][2], 'station tools/harness.py')

    def test_other_pins_are_never_called_matched(self):
        rc, out = self.assemble('--pin', f'mARScom-station={self.sha}')
        self.assertEqual(rc, 0, out)
        self.assertIn('receipt not checked', out)

    def test_missing_mirror_is_refused(self):
        rc, out = self.assemble('--pin', 'mARScom-web=' + '1' * 40)
        self.assertEqual((rc, out.split(':')[0]), (2, 'REFUSED'), out)

    def test_short_sha_is_refused(self):
        self.assertEqual(self.assemble('--pin', 'mARScom-station=abc')[0], 2)

    def test_old_workspace_is_refused(self):
        (self.tmp/'work').mkdir()
        self.assertEqual(self.assemble()[0], 2)

    def test_a_download_in_the_assembly_fails(self):
        self.script('bash -c "exec 3<>/dev/tcp/1.1.1.1/443"')
        rc, out = self.assemble()
        self.assertEqual(rc, 1, out)
        self.assertIn('unreachable', out)

    def test_assemblies_that_differ_fail(self):
        self.script('cd station; date +%N > drift; git add drift; '
                    'git -c user.name=t -c user.email=t@localhost commit -qm drift')
        rc, out = self.assemble()
        self.assertEqual(rc, 1, out)
        self.assertIn('differs: files station drift', out)

    def test_failed_receipt_step_fails(self):
        (self.index/'check-candidate.py').write_text('raise SystemExit("wrong tree")')
        self.assertEqual(self.assemble()[0], 1)

    def test_compare_names_a_lost_file_and_a_changed_mode(self):
        a, b = self.tmp/'a.json', self.tmp/'b.json'
        a.write_text(json.dumps({'files': {'x': ['100755', 'b', 's'], 'y': ['100644', 'b', 's']}}))
        b.write_text(json.dumps({'files': {'x': ['100644', 'b', 's']}}))
        rc, out = self.call('compare', a, b)
        self.assertEqual(rc, 1)
        self.assertIn('differs: files x', out)
        self.assertIn('only in the first: files y', out)
        self.assertEqual(self.call('compare', a, a)[0], 0)
        self.assertEqual(self.call('compare', a, self.tmp/'none')[0], 2)


if __name__ == '__main__':
    unittest.main()
