# SPDX-License-Identifier: GPL-3.0-or-later
"""Run a single offline unittest file. Report actual callbacks, including skips."""
import importlib.util
import json
from pathlib import Path
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))


class Receipts(unittest.TextTestResult):
    def startTest(self, test):
        self.started = time.monotonic()
        self.outcome = "HARNESS", "no success callback"
        super().startTest(test)

    def addSuccess(self, test):
        self.outcome = "PASS", ""
        super().addSuccess(test)

    def addSkip(self, test, reason):
        self.outcome = "NOT RUN", reason or "unittest skipped"
        super().addSkip(test, reason)

    def addFailure(self, test, err):
        self.outcome = "FAIL", type(err[1]).__name__
        super().addFailure(test, err)

    def addError(self, test, err):
        self.outcome = "HARNESS", type(err[1]).__name__
        super().addError(test, err)

    def addSubTest(self, test, subtest, err):
        if err:
            self.outcome = "FAIL", "failed subtest"
        super().addSubTest(test, subtest, err)

    def stopTest(self, test):
        name = type(test).__name__ + "." + test._testMethodName
        status, reason = self.outcome
        print(json.dumps([name, status, time.monotonic() - self.started, reason]),
              file=self.receipts, flush=True)
        super().stopTest(test)


def run(path, destination):
    sys.path[:0] = [str(path.parent), str(Path.cwd())]
    spec = importlib.util.spec_from_file_location(path.stem, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[path.stem] = module
    spec.loader.exec_module(module)
    if path.name == "test_views.py":
        module.root = Path.cwd().parent
    loader = unittest.TestLoader()
    if path.name == "test_operator_setup.py":
        suite = loader.loadTestsFromTestCase(module.Restart)
    else:
        suite = loader.loadTestsFromModule(module)
    with destination.open("x") as output:
        Receipts.receipts = output
        result = unittest.TextTestRunner(verbosity=2, resultclass=Receipts).run(suite)
    return int(not result.wasSuccessful() or not result.testsRun)


if __name__ == "__main__":
    sys.exit(run(Path(sys.argv[1]).resolve(), Path(sys.argv[2])))
