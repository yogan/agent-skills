#!/usr/bin/env python3
"""That `test_findings.py`, which once leaked three temp folders per run, leaves none behind.

`test_repo_hygiene.py` checks every test file for this by reading it, which can be satisfied and
still leak, so this measures, on the one file with a history. It runs that whole file again, so it
is a file of its own: importing it, this is selected by a change that reaches it and by no other.

The run gets a TMPDIR of its own, which has to be empty afterwards. The shared temp folder would
also show what other test files, running at the same time, have in flight.

Run: `python3 test_findings_leftovers.py`
"""
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_findings  # noqa: E402

# Left in TMPDIR by tools we shell out to, not by us. Listed by name rather than skipped by a
# loose pattern, so anything NEW that appears fails the check and has to be looked at.
NOT_OURS = {"node-compile-cache"}


class TestLeftovers(unittest.TestCase):
    def test_the_file_that_leaked_leaves_its_temp_dir_empty(self):
        with tempfile.TemporaryDirectory() as sandbox:
            proc = subprocess.run([sys.executable, test_findings.__file__], capture_output=True, text=True,
                                  env={**os.environ, "TMPDIR": sandbox})
            self.assertEqual(proc.returncode, 0, proc.stderr[-2000:])
            self.assertEqual(sorted(p.name for p in Path(sandbox).iterdir() if p.name not in NOT_OURS), [])


if __name__ == "__main__":
    unittest.main()
