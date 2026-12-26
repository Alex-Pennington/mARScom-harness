# SPDX-License-Identifier: GPL-3.0-or-later
"""Negative tests of inventory.py on a small made suite: python3 -I docs/harness-simplification/test_inventory.py"""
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
SPEC = importlib.util.spec_from_file_location('inventory', Path(__file__).with_name('inventory.py'))
inventory = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(inventory)

LEG = '''"""A leg."""
LIMIT_S = 30
DIRECTIONS = (('a', 'b'), ('b', 'a'))
def walk(io):
    # a comment
    for src, dst in DIRECTIONS:
        io.step(src, dst, LIMIT_S)
'''
TEST = '''import unittest
class Base(unittest.TestCase):
    def test_send(self):
        self.assertEqual(1, 1)
        self.assertLess(2, 5)
class Child(Base):
    pass
if __name__ == '__main__':
    unittest.main()
'''
SPEC_TS = '''import { test, expect } from '@playwright/test'
const URL = /http:\\/\\/x/ // not a comment ` in here
test.describe('a group', () => {
  test('sends (one way)', async () => { expect(`${[1].map((x) => `)${x}`)}`).toBe(1) })
  test("receives", async () => { expect(2).toBeLessThan(5) })
})
'''
MENU = '''#!/bin/bash
STEP_NAMES="first second"
STEP_MANUAL="by-hand"
c_off() {
  off a 10   # the end
}
c_off
'''


class Inventory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.station = self.tmp/'suite/station'
        targets = [{'id': 'unit:x', 'kind': 'unit', 'run': ['tests/test_x.py'], 'paths': ['a'], 'needs': []},
                   {'id': 'st:first', 'kind': 'station', 'run': 'first', 'needs': [], 'paths': []},
                   {'id': 'st:second', 'kind': 'station', 'run': 'second', 'needs': ['st:first'], 'paths': []}]
        self.manifest = {'targets': targets, 'systems': {'choice6': ['st:first', 'st:second']}, 'run_everything': ['b'], 'no_tests': []}
        self.write('tools/harness_targets.json', json.dumps(self.manifest))
        self.write('tools/agent_walk.py', 'T0_CHECKS = ()\n')
        self.write('tools/x_leg.py', LEG)
        self.write('tests/test_x.py', TEST)
        self.write('apps/gale-web/e2e/x.spec.ts', SPEC_TS)
        self.write('scripts/test-menu.sh', MENU)
        self.write('docs/test-procedure.md', '# T\n## By hand\nIt passes in fewer than 10 presses.\n## Setup\nx\n')
        self.write('CMakeLists.txt', 'add_test(NAME one COMMAND one --limit 5)\n')
        self.write('core.c', '', core=True)
        self.write('../../contracts/v1/H.layers.json', json.dumps({'modules': {
            'tools/x_leg.py': 'STEP', 'scripts/test-menu.sh': 'MENU'}, 'layers': {'STEP': {'may': []}}}))
        self.base = self.scan('base.json')

    def write(self, path, text, core=False):
        file = (self.tmp/'suite/station-core/P' if core else self.station)/path
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(text)

    def edit(self, path, old, new):
        text = (self.station/path).read_text()
        self.assertEqual(text.count(old), 1, old)
        (self.station/path).write_text(text.replace(old, new))

    def call(self, *args):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            rc = inventory.main([str(a) for a in args])
        return rc, out.getvalue()

    def scan(self, name, *more):
        files = {}
        for label, root in (('station', self.station), ('core', self.tmp/'suite/station-core/P')):
            if not (root/'.git').exists():
                subprocess.run(['git', 'init', '-q', root], check=True)
            subprocess.run(['git', '-C', root, 'add', '-A'], check=True)
            files[label] = {p: ['100644', '0', 'station x'] for p in inventory.tracked(root)}
        (self.tmp/'manifest.json').write_text(json.dumps({'files': files}))
        rc, out = self.call('scan', self.tmp/'suite', self.tmp/'contracts', self.tmp/name, *more)
        self.assertEqual(rc, 0, out)
        return self.tmp/name

    def changed(self, *expected, rc=1, more=()):
        got, out = self.call('compare', self.base, self.scan('new.json'), *more)
        self.assertEqual(got, rc, out)
        for text in expected:
            self.assertIn(text, out)
        return out

    def test_no_change_and_a_comment_are_equal(self):
        self.changed('PASS: 0', rc=0)
        self.edit('tools/x_leg.py', '# a comment', '# other words')
        self.edit('scripts/test-menu.sh', '# the end', '# words')
        self.changed('PASS: 0', rc=0)

    def test_missing_assertion(self):
        self.edit('tests/test_x.py', '        self.assertLess(2, 5)\n', '')
        self.changed('CHANGED case:tests/test_x.py::Base.test_send: checks 2 -> 1')

    def test_missing_browser_assertion(self):
        self.edit('apps/gale-web/e2e/x.spec.ts', 'expect(2).toBeLessThan(5)', '')
        self.changed('CHANGED case:apps/gale-web/e2e/x.spec.ts::receives: checks 1 -> 0')

    def test_changed_limit(self):
        self.edit('tools/x_leg.py', 'LIMIT_S = 30', 'LIMIT_S = 90')
        self.changed('value:tools/x_leg.py::LIMIT_S: numbers [30.0] -> [90.0]')

    def test_changed_limit_of_a_registered_program(self):
        self.edit('CMakeLists.txt', '--limit 5', '--limit 9')
        self.changed('CHANGED ctest:station/CMakeLists.txt::one')

    def test_lost_direction(self):
        self.edit('tools/x_leg.py', ", ('b', 'a')", ',')
        self.changed('CHANGED value:tools/x_leg.py::DIRECTIONS')

    def test_reordered_steps_and_lost_prerequisite(self):
        self.manifest['systems']['choice6'].reverse()
        self.manifest['targets'][2]['needs'] = []
        self.write('tools/harness_targets.json', json.dumps(self.manifest))
        self.edit('scripts/test-menu.sh', 'first second', 'second first')
        self.changed('order:choice6: st:first st:second -> st:second st:first', 'needs:st:second: st:first -> ',
                     'order:menu steps: first second -> second first')

    def test_skipped_manual_step(self):
        self.edit('scripts/test-menu.sh', 'by-hand', '')
        self.edit('docs/test-procedure.md', '## By hand\nIt passes in fewer than 10 presses.\n', '')
        self.changed('order:menu manual steps: by-hand -> ', 'LOST manual:By hand')

    def test_changed_manual_limit(self):
        self.edit('docs/test-procedure.md', '10 presses', '20 presses')
        self.changed('manual:By hand: numbers [10.0] -> [20.0]')

    def test_lost_cleanup(self):
        self.edit('scripts/test-menu.sh', '  off a 10   # the end\n', '  :\n')
        self.changed('CHANGED code:scripts/test-menu.sh::c_off')

    def test_new_skip(self):
        self.edit('tests/test_x.py', '    def test_send', '    @unittest.skip("x")\n    def test_send')
        self.changed('can now be skipped')

    def test_unregistered_case(self):
        self.write('tests/test_y.py', TEST)
        self.changed('UNREGISTERED case:tests/test_y.py::Base.test_send: no target runs it')

    def test_a_nested_start_is_seen_and_its_loss_too(self):
        self.write('tests/more.py', TEST)
        self.edit('tests/test_x.py', '        self.assertLess(2, 5)\n',
                  "        self.assertLess(2, 5)\n        subprocess.run([ROOT / 'tests/more.py'], check=True)\n")
        self.base = self.scan('base.json')
        self.assertEqual(json.loads(self.base.read_text())['rows']['case:tests/more.py::Base.test_send']['via'], ['unit:x'])
        self.edit('tests/test_x.py', "        subprocess.run([ROOT / 'tests/more.py'], check=True)\n", '')
        self.changed("started by ['unit:x'] -> []")

    def test_a_common_word_is_not_a_nested_start(self):
        self.write('CMakeLists.txt', 'add_test(NAME one COMMAND sh -c x)\n')
        self.edit('tests/test_x.py', '        self.assertLess(2, 5)\n', "        subprocess.run(['sh', 'main'])\n")
        self.assertNotIn('via', json.loads(self.scan('n.json').read_text())['rows']['ctest:station/CMakeLists.txt::one'])

    def test_lost_registration(self):
        self.manifest['targets'][0]['run'] = []
        self.write('tools/harness_targets.json', json.dumps(self.manifest))
        self.changed("runs in ['unit:x'] -> []")

    def test_inherited_case_is_seen_by_the_loader(self):
        self.base = self.scan('base.json', '--load', sys.executable)
        rows = json.loads(self.base.read_text())['rows']
        self.assertEqual(rows['loaded:tests/test_x.py::Child.test_send']['runs'], ['unit:x'])
        self.edit('tests/test_x.py', 'class Child(Base):', 'class Child:')
        rc, out = self.call('compare', self.base, self.scan('new.json', '--load', sys.executable))
        self.assertEqual(rc, 1)
        self.assertIn('LOST loaded:tests/test_x.py::Child.test_send', out)

    def test_a_file_that_does_not_load_is_refused(self):
        self.edit('tests/test_x.py', 'import unittest\n', 'import unittest, no_such_module\n')
        rc, out = self.call('scan', self.tmp/'suite', self.tmp/'contracts', self.tmp/'n.json', '--load', sys.executable)
        self.assertEqual((rc, out[:8]), (2, 'REFUSED:'), out)

    def test_reviewed_successor(self):
        self.edit('docs/test-procedure.md', '## By hand', '## By a person')
        file = self.tmp/'s.json'
        row = {'to': 'manual:By a person', 'reviewer': 'r', 'why': 'renamed'}
        for change, rc in (({}, 0), ({'reviewer': ''}, 1), ({'to': 'manual:none'}, 1), ({'to': None}, 1),
                           ({'to': None, 'owner': 'agreed'}, 0)):
            file.write_text(json.dumps({'manual:By hand': {**row, **change}}))
            self.changed(rc=rc, more=('--successors', file))

    def test_unreadable_script_is_marked(self):
        rows = inventory.script_rows('x.spec.ts', "test('a', () => { expect(1) ")
        self.assertIn('opaque', rows['code:x.spec.ts::(file)'])

    def test_two_python_versions_are_refused(self):
        doc = json.loads(self.base.read_text())
        (self.tmp/'old.json').write_text(json.dumps({**doc, 'python': '3.1'}))
        self.assertEqual(self.call('compare', self.tmp/'old.json', self.base)[0], 2)

    def test_missing_inputs_are_refused(self):
        self.assertEqual(self.call('compare', self.base, self.tmp/'none')[0], 2)
        (self.tmp/'empty.json').write_text('{"format": "marscom-inventory-1", "rows": {}}')
        self.assertEqual(self.call('compare', self.base, self.tmp/'empty.json')[0], 2)
        (self.station/'docs/test-procedure.md').unlink()
        self.assertEqual(self.call('scan', self.tmp/'suite', self.tmp/'contracts', self.tmp/'n.json')[0], 2)


if __name__ == '__main__':
    unittest.main()
