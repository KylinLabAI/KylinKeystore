"""Integration tests: the E2E layer is driven by the single build entry only.

Run with: python3 -m unittest discover -s test/integration -v
"""

import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BUILD_PY = ROOT / "scripts" / "build.py"
WORKFLOWS = ROOT / ".github" / "workflows"


def run_build(*args):
    return subprocess.run([sys.executable, str(BUILD_PY), *args], cwd=str(ROOT),
                         capture_output=True, text=True, check=False)


class BuildEntryTests(unittest.TestCase):
    def test_dry_run_gate_is_green_in_this_checkout(self):
        proc = run_build("build", "--dry-run")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_publish_dry_run_does_not_break_on_e2e_namespace(self):
        # cmd_publish reuses cmd_build(args) whose parser has no --e2e option.
        # The precondition is a bare staging root: the expected end state is
        # the "nothing to publish" message — NOT an AttributeError. CI runs this
        # suite after the packaging rows in the same workspace, so a populated
        # build/dist would legitimately fail the version check (Engine §4.3);
        # hide whatever is staged so the assertion stays about the parser.
        dist = ROOT / "build" / "dist"
        hidden = ROOT / "build" / "dist.__bare_tree__"
        if hidden.exists():
            shutil.rmtree(hidden)
        relocated = dist.exists()
        if relocated:
            dist.rename(hidden)
        try:
            proc = run_build("publish", "--dry-run")
        finally:
            if relocated:
                hidden.rename(dist)
        self.assertNotIn("AttributeError", proc.stdout + proc.stderr)
        self.assertIn("publish kylinkeystore", proc.stdout)
        self.assertIn("nothing to publish", proc.stderr)

    def test_e2e_is_option_of_build_and_test_only(self):
        # Match the argparse OPTION line, not prose that merely mentions --e2e
        # (the --dry-run help text names it as an exception).
        option_line = re.compile(r"(?m)^\s+--e2e\b")
        for sub in ("build", "test"):
            proc = run_build(sub, "--help")
            self.assertEqual(proc.returncode, 0)
            self.assertIsNotNone(option_line.search(proc.stdout))
            self.assertIn("--app", proc.stdout)
            self.assertIn("--negative-missing-lib", proc.stdout)
        for sub in ("clean", "package", "publish"):
            proc = run_build(sub, "--help")
            self.assertEqual(proc.returncode, 0)
            self.assertIsNone(option_line.search(proc.stdout))

    def test_build_e2e_dry_run_really_validates_and_logs_the_run_helper(self):
        proc = run_build("build", "--e2e", "--dry-run", "--platform", "darwin-arm64")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("cell(s) validated", proc.stdout)
        self.assertIn("test/e2e/scripts/run.py", proc.stdout)
        self.assertIn("--build-only", proc.stdout)

    def test_test_e2e_dry_run_delegates_to_both_helpers(self):
        proc = run_build("test", "--e2e", "--dry-run", "--app",
                         "sampleMacNodeTest", "--version", "v0.1.0-rc1")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("test/e2e/scripts/run.py", proc.stdout)
        self.assertIn("test/e2e/scripts/compare.py", proc.stdout)
        self.assertIn("golden/v1.json", proc.stdout)

    def test_negative_mode_uses_its_own_golden_and_negative_selection(self):
        proc = run_build("test", "--e2e", "--dry-run", "--negative-missing-lib")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertIn("golden/negative-v1.json", proc.stdout)
        compare_lines = [line for line in proc.stdout.splitlines()
                         if "test/e2e/scripts/compare.py" in line]
        self.assertEqual(len(compare_lines), 1)
        self.assertIn("--negative-missing-lib", compare_lines[0])

    def test_strict_e2e_dry_run_fails_closed_until_the_apps_land(self):
        # A real fail-closed gate, not a green dry-run that proves nothing.
        proc = run_build("build", "--e2e", "--dry-run", "--strict")
        self.assertNotEqual(proc.returncode, 0)
        self.assertIn("contract validation failed", proc.stdout + proc.stderr)

    def test_e2e_option_does_not_change_normal_test_path(self):
        proc = run_build("test", "--dry-run", "--lang", "rust")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertNotIn("--build-only", proc.stdout)


class CiOrchestrationTests(unittest.TestCase):
    def test_new_workflows_call_only_the_build_entry(self):
        for name in ("pr-gate.yml", "e2e-cadence.yml"):
            path = WORKFLOWS / name
            text = path.read_text(encoding="utf-8")
            self.assertIn("scripts/build.py", text)
            for forbidden in ("sample_runner.py", "test/runners/e2e.py",
                              "test/runners/conformance.py", "rustup target add",
                              "curl ", "npm run ", "cargo build"):
                self.assertNotIn(forbidden, text,
                                 "%s must not inline %r" % (name, forbidden))

    def test_workflow_does_not_inline_user_input_into_a_shell(self):
        text = (WORKFLOWS / "e2e-cadence.yml").read_text(encoding="utf-8")
        for line in text.splitlines():
            if line.lstrip().startswith("run:"):
                self.assertNotIn("${{ inputs.version }}", line)

    def test_four_cadence_stages_are_declared(self):
        text = (WORKFLOWS / "e2e-cadence.yml").read_text(encoding="utf-8")
        self.assertIn("pull_request", text)
        self.assertIn("workflow_dispatch", text)
        self.assertIn("schedule", text)
        self.assertIn("--e2e", text)
        self.assertIn("upload-artifact", text)
        self.assertIn("if: failure()", text)
        self.assertIn("KYLINKEYSTORE_E2E_APPS_READY", text)

    def test_failure_artifacts_are_collected_from_the_results_directory(self):
        for name in ("pr-gate.yml", "e2e-cadence.yml"):
            text = (WORKFLOWS / name).read_text(encoding="utf-8")
            self.assertIn("kylinkeystore/e2e-results", text)


if __name__ == "__main__":
    unittest.main()
