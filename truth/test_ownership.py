# SPDX-License-Identifier: GPL-3.0-or-later
"""Unit checks for the offline ownership comparison. See OWNERSHIP.md for the full rehearsal."""
import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ownership as o


class Ownership(unittest.TestCase):
    def test_duplicate_owner(self):
        with self.assertRaisesRegex(ValueError, 'duplicate owner'):
            o.bindings(['station a scripts/menu', 'harness b scripts/menu'])

    def test_mode_blob_and_source(self):
        owners = o.bindings(['station script scripts/menu'])
        children = {'mARScom-station': {'script': ['100755', 'original']}}
        o.overlay(owners, children, {'scripts/menu': ['100755', 'original']})
        for value in (['100644', 'original'], ['100755', 'altered'], None):
            with self.assertRaisesRegex(ValueError, 'wrong blob or mode'):
                o.overlay(owners, children, {'scripts/menu': value})
        children['mARScom-station'].clear()
        with self.assertRaisesRegex(ValueError, 'wrong blob or mode'):
            o.overlay(owners, children, {})

    def test_legacy_copy_versus_separate_role(self):
        owners = o.bindings(['harness tools/a.py tools/a.py', 'web operator/tools/a.py tools/b.py'])
        blobs = {'mARScom-web': {'operator/tools/a.py': ['100644', 'other']},
                 'mARScom-station': {'tools/a.py': ['100644', 'same']},
                 'mARScom-audit': {'harness/tools/a.py': ['100755', 'same']}}
        result = o.alternatives(owners, blobs, {'tools/a.py': ['100644', 'same']})
        self.assertEqual({row['repo']: row['matches'] for row in result},
                         {'mARScom-station': True, 'mARScom-audit': False})

    def test_manifest_preserves_checks_and_counts(self):
        a = {'targets': [{'id': 'one', 'run': ['a', 'b']}, {'id': 'two'}],
             'file_needs': {'a': ['env:INPUT']}, 'systems': {'chain': ['one', 'two']}}
        b = {'targets': [{'id': 'one', 'run': ['b', 'a']}, {'id': 'other'}],
             'systems': {'chain': ['two', 'one']}}
        diff = o.manifest_delta(a, b)
        self.assertEqual(diff['targets'], dict(extra=['other'], omitted=['two'], changed=['one']))
        self.assertEqual(diff['systems']['changed'], ['chain'])
        self.assertEqual(diff['file_needs']['omitted'], ['a'])

    def test_wrong_index_digest(self):
        with tempfile.TemporaryDirectory() as d:
            index = Path(d) / 'index'
            release = Path(d) / 'pair'
            for folder in (index, release):
                folder.mkdir()
                (folder / o.PINS).write_text('other')
                (folder / o.RECEIPT).write_text(json.dumps({o.PINS: hashlib.sha256(b'pinned').hexdigest()}))
            with self.assertRaisesRegex(ValueError, 'wrong index digest'):
                o.check_receipt(index, release)

    def test_unrelated_failure_is_not_a_detection(self):
        with self.assertRaisesRegex(ValueError, 'unrelated'):
            o.rejected(lambda: o.require(False, 'unrelated'), 'intended')
        with self.assertRaisesRegex(ValueError, 'failed to detect'):
            o.rejected(lambda: None, 'intended')


if __name__ == '__main__':
    unittest.main()
