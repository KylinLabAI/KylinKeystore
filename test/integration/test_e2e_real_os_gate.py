"""Integration tests: the E2E harness stays hermetic unless real-OS is opted in.

Run with: python3 -m unittest discover -s test/integration -v
"""

import os
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "test" / "runners" / "e2e.py"


def run_e2e(*args, extra_env=None):
    environment = os.environ.copy()
    environment.pop("KYLINKEYSTORE_RUN_REAL_OS", None)
    if extra_env:
        environment.update(extra_env)
    return subprocess.run([sys.executable, str(E2E), *args], cwd=str(ROOT),
                          env=environment, capture_output=True, text=True, check=False)


class E2ERealOsGateTests(unittest.TestCase):
    def test_default_run_skips_without_loading_the_core(self):
        proc = run_e2e("--lang", "python", "--case", "E2E-03",
                       "--mode", "in-process", "--no-build", "--strict")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("core: not loaded", proc.stdout)
        self.assertIn("e2e=E2E-03 result=skip reason=real-OS validation is opt-in",
                      proc.stdout)
        self.assertIn("0 unexpected", proc.stdout)

    def test_help_documents_both_opt_ins(self):
        proc = run_e2e("--help")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("--real-os", proc.stdout)
        self.assertIn("KYLINKEYSTORE_RUN_REAL_OS", proc.stdout)


if __name__ == "__main__":
    unittest.main()
