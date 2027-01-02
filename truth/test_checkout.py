# SPDX-License-Identifier: GPL-3.0-or-later
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]/'tools/offline'))
import checkout


class Checkout(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.source, self.station = self.root/'checkout', self.root/'station'
        for folder in self.source, self.station:
            folder.mkdir()
        for f in 'first', 'second':
            (self.station/f).write_text('old')
        self.routes = {'file': ['first', 'second']}

    def stage(self, *paths):
        checkout.project(self.source, self.station, self.routes, paths)

    def test_every_destination_and_mode(self):
        path = self.source/'file'
        path.write_text('new')
        path.chmod(0o755)
        self.stage('file')
        for name in self.routes['file']:
            dest = self.station/name
            self.assertEqual(dest.read_text(), 'new')
            self.assertEqual(dest.stat().st_mode & 0o777, 0o755)

    def test_deletion(self):
        self.stage('file')
        self.assertFalse(any(self.station.iterdir()))

    def test_untracked_or_renamed_input_refuses_if_unknown(self):
        (self.source/'new').touch()
        with self.assertRaisesRegex(ValueError, 'unmapped'):
            self.stage('new')

    def test_links_and_unknown_components_refuse(self):
        (self.source/'file').symlink_to(self.station/'first')
        with self.assertRaisesRegex(ValueError, 'unsupported'):
            self.stage('file')
        with self.assertRaisesRegex(ValueError, 'unknown'):
            checkout.mapped(self.root, 'other')
        (self.root/'station-files.txt').touch()
        with self.assertRaisesRegex(ValueError, 'path map'):
            checkout.mapped(self.root, 'mARScom-station')


if __name__ == '__main__':
    unittest.main()
