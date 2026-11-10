"""Offline unit tests for the external-consumer E2E contract.

Run with: python3 -m unittest discover -s test/unit -v
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
E2E = ROOT / "test" / "e2e"
sys.path.insert(0, str(ROOT / "test" / "tools"))
sys.path.insert(0, str(E2E / "scripts"))

from canonical_json import canonical_bytes, read_json, write_canonical  # noqa: E402
import compare  # noqa: E402
import run  # noqa: E402


class CaseSetTests(unittest.TestCase):
    def test_case_ids_are_c01_through_c09(self):
        cases = read_json(E2E / "cases" / "v1.json")
        self.assertEqual(cases["case_set"], "v1")
        self.assertEqual(cases["abi_major"], 1)
        self.assertEqual([c["case_id"] for c in cases["cases"]],
                         ["C%02d" % n for n in range(1, 10)])

    def test_abi_major_matches_the_public_header(self):
        header = (ROOT / "core" / "include" / "kylinkeystore.h").read_text(encoding="utf-8")
        match = re.search(r"#define\s+KYLINKEYSTORE_ABI_MAJOR\s+(\d+)", header)
        self.assertIsNotNone(match, "header must declare the C ABI major version")
        self.assertEqual(int(match.group(1)), read_json(E2E / "cases" / "v1.json")["abi_major"])

    def test_every_case_uses_a_fixed_golden_literal(self):
        for case in read_json(E2E / "cases" / "v1.json")["cases"]:
            self.assertIn("expect", case)
            self.assertIsInstance(case["expect"]["error_code"], int)
            self.assertIsInstance(case["expect"]["value"], str)

    def test_goldens_match_every_case_expectation(self):
        cases = read_json(E2E / "cases" / "v1.json")["cases"]
        normal = [c for c in cases if c.get("mode") != "negative"]
        negative = [c for c in cases if c.get("mode") == "negative"]
        golden = read_json(E2E / "golden" / "v1.json")["results"]
        neg_golden = read_json(E2E / "golden" / "negative-v1.json")["results"]
        self.assertEqual(len(normal), 8)
        self.assertEqual(len(negative), 1)
        self.assertEqual(len(golden), 8)
        self.assertEqual(len(neg_golden), 1)
        for case, row in zip(normal, golden):
            self.assertEqual(row["case_id"], case["case_id"])
            self.assertTrue(row["ok"])
            self.assertEqual(row["error_code"], case["expect"]["error_code"])
            self.assertEqual(row["value"], case["expect"]["value"])
        self.assertEqual(neg_golden[0]["case_id"], negative[0]["case_id"])
        self.assertEqual(neg_golden[0]["error_code"], negative[0]["expect"]["error_code"])
        self.assertEqual(neg_golden[0]["value"], negative[0]["expect"]["value"])

    def test_golden_payload_has_no_environment_metadata(self):
        golden = read_json(E2E / "golden" / "v1.json")
        self.assertEqual(set(golden), {"results"})
        for row in golden["results"]:
            self.assertEqual(set(row), {"case_id", "ok", "error_code", "value"})
        self.assertNotIn("timestamp", json.dumps(golden))
        self.assertNotIn(str(ROOT), json.dumps(golden))


class MatrixTests(unittest.TestCase):
    def setUp(self):
        self.matrix = read_json(E2E / "apps" / "matrix.json")

    def test_eleven_apps_cover_eleven_languages_and_six_platforms(self):
        apps = self.matrix["apps"]
        self.assertEqual(len(apps), 11)
        self.assertEqual(self.matrix["coverage"]["apps"], 11)
        self.assertEqual(len({a["language"] for a in apps}), 11)
        self.assertEqual(len({a["platform"] for a in apps if a["platform"] != "any"}), 6)
        self.assertEqual(sum(a["axis"] == "platform-primary" for a in apps), 6)
        self.assertEqual(sum(a["axis"] == "language-primary" for a in apps), 5)

    def test_dual_arch_macos_cell_is_selectable(self):
        apps = [a for a in self.matrix["apps"] if a["name"] == "sampleMacNodeTest"]
        self.assertEqual(len(apps), 1)
        self.assertEqual(apps[0]["platforms"], ["darwin-arm64", "darwin-x64"])
        x64 = run.select_apps(platform="darwin-x64")
        self.assertEqual([c["name"] for c in x64], ["sampleMacNodeTest"])
        self.assertIn("sampleMacNodeTest",
                      [c["name"] for c in run.select_apps(platform="darwin-arm64")])

    def test_empty_selection_never_becomes_a_green_cell(self):
        with self.assertRaises(ValueError):
            run.select_apps(platform="solaris-x64")
        with self.assertRaises(ValueError):
            run.select_apps(app="notACell")

    def test_negative_mode_selects_only_override_cells(self):
        cells = run.select_apps(negative=True)
        self.assertTrue(cells)
        self.assertTrue(all(c["negative_missing_lib"] for c in cells))
        self.assertNotIn("sampleIOSSwiftTest", [c["name"] for c in cells])

    def test_headless_browser_wasm_cell_and_arkts_cell_exist(self):
        apps = self.matrix["apps"]
        wasm = [a for a in apps if a["language"] == "Wasm"]
        self.assertEqual(len(wasm), 1)
        self.assertTrue(wasm[0].get("headless_browser"))
        arkts = [a for a in apps if a["language"] == "ArkTS"]
        self.assertEqual(len(arkts), 1)
        self.assertEqual(arkts[0]["platform"], "ohos-arm64")

    def test_android_cells_use_the_delivered_arm64_slice(self):
        for app in self.matrix["apps"]:
            if app["platform"] == "android-arm64":
                self.assertNotIn("x86_64", json.dumps(app))

    def test_matrix_declares_no_repo_local_paths(self):
        text = json.dumps(self.matrix)
        for token in ("core/", "wrappers/", "build/", "vendor/", "file:", "path:",
                      "KYLINKEYSTORE_LIB"):
            self.assertNotIn(token, text, "matrix must not declare %r" % token)
        for app in self.matrix["apps"]:
            self.assertEqual(run.validate_entrypoint(app),
                             E2E / app["entrypoint"])

    def test_declaration_and_committed_lock_are_frozen(self):
        decl = read_json(E2E / "kylinartifacts.json")
        lock = read_json(E2E / "kylinartifacts.lock")
        self.assertEqual(decl["product"], lock["product"])
        self.assertEqual(decl["version"], lock["version"])
        self.assertEqual(lock["resolution"], "frozen")
        self.assertEqual(len(decl["langs"]), 11)
        self.assertNotIn("auto", json.dumps(decl))
        self.assertEqual(len(lock["core_slices"]), 7)
        self.assertIn("v0.1.0", lock["versions"])
        self.assertIn("v0.1.0-rc1", lock["versions"])
        self.assertIn("rust-any", lock["pending_wrapper_assets"])


class CanonicalJsonTests(unittest.TestCase):
    def test_encoding_is_stable_and_sorted(self):
        a = canonical_bytes({"b": 1, "a": "密钥"})
        b = canonical_bytes({"a": "密钥", "b": 1})
        self.assertEqual(a, b)
        self.assertEqual(a, '{"a":"密钥","b":1}'.encode("utf-8"))

    def test_nan_is_rejected(self):
        with self.assertRaises(ValueError):
            canonical_bytes({"value": float("nan")})


class CompareTests(unittest.TestCase):
    def setUp(self):
        self.golden = E2E / "golden" / "v1.json"
        self.apps = read_json(E2E / "apps" / "matrix.json")["apps"]
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.results = Path(self.tmp.name)

    def _write_all(self):
        payload = {"results": read_json(self.golden)["results"]}
        for app in self.apps:
            write_canonical(self.results / (app["name"] + ".json"), payload)

    def test_identical_payloads_pass_byte_identically(self):
        self._write_all()
        self.assertEqual(compare.compare(self.golden, self.results, self.apps, True), 0)
        report = read_json(self.results / "comparison.json")
        self.assertEqual(report["mismatches"], [])
        self.assertEqual(len(report["compared"]), 11)

    def test_one_changed_byte_fails_the_gate(self):
        self._write_all()
        target = self.results / (self.apps[0]["name"] + ".json")
        payload = read_json(target)
        payload["results"][0]["value"] = "tampered"
        write_canonical(target, {"results": payload["results"]})
        self.assertEqual(compare.compare(self.golden, self.results, self.apps, True), 1)

    def test_missing_cell_is_a_failure_under_strict(self):
        self._write_all()
        (self.results / (self.apps[0]["name"] + ".json")).unlink()
        self.assertEqual(compare.compare(self.golden, self.results, self.apps, True), 1)

    def test_negative_golden_is_independent_of_the_normal_payload(self):
        neg = read_json(E2E / "golden" / "negative-v1.json")["results"]
        self.assertEqual([row["case_id"] for row in neg], ["C08"])
        self.assertNotEqual(canonical_bytes(neg),
                            canonical_bytes(read_json(self.golden)["results"]))

    def test_negative_compare_uses_the_same_cells_as_the_run_helper(self):
        run_cells = [c["name"] for c in run.select_apps(negative=True)]
        cmp_cells = [c["name"] for c in compare.select_apps(negative=True)]
        self.assertEqual(cmp_cells, run_cells)
        self.assertLess(len(cmp_cells), 11)
        neg_golden = E2E / "golden" / "negative-v1.json"
        payload = {"results": read_json(neg_golden)["results"]}
        cells = compare.select_apps(negative=True)
        for cell in cells:
            write_canonical(self.results / (cell["name"] + ".json"), payload)
        self.assertEqual(compare.compare(neg_golden, self.results, cells, True), 0)


class RunHelperTests(unittest.TestCase):
    def _run(self, *args):
        return subprocess.run(
            [sys.executable, str(E2E / "scripts" / "run.py"), *args],
            capture_output=True, text=True, check=False)

    def test_build_only_validates_without_running_apps(self):
        proc = self._run("--build-only", "--app", "sampleMacNodeTest")
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("sampleMacNodeTest", proc.stdout)

    def test_unknown_selection_fails_closed(self):
        proc = self._run("--build-only", "--platform", "solaris-x64")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("no E2E cell matched", proc.stderr)

    def test_strict_build_only_fails_closed_on_missing_app_sources(self):
        proc = self._run("--build-only", "--strict")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("consumer app sources not present", proc.stderr)

    def test_candidate_version_pinned_in_lock_is_accepted(self):
        proc = self._run("--build-only", "--version", "v0.1.0-rc1")
        self.assertEqual(proc.returncode, 0, proc.stderr)

    def test_version_not_in_lock_is_rejected(self):
        proc = self._run("--build-only", "--version", "v9.9.9")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("not pinned in the committed lock", proc.stderr)

    def test_illegal_version_shape_is_rejected(self):
        proc = self._run("--build-only", "--version", "v1.0; rm -rf /")
        self.assertEqual(proc.returncode, 2)
        self.assertIn("illegal version shape", proc.stderr)

    def test_real_run_fails_closed_without_the_published_bytes_resolver(self):
        clean_env = {"PATH": os.environ.get("PATH", ""),
                     "HOME": os.environ.get("HOME", "")}
        proc = subprocess.run(
            [sys.executable, str(E2E / "scripts" / "run.py"),
             "--app", "sampleMacNodeTest"],
            env=clean_env, capture_output=True, text=True, check=False)
        self.assertEqual(proc.returncode, 2)
        self.assertIn("published-bytes resolver unavailable", proc.stderr)


class PreflightTests(unittest.TestCase):
    def test_resolver_is_found_through_kylinartifacts_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp)
            (store / "scripts").mkdir()
            cli = store / "scripts" / "kyart.py"
            cli.write_text("# resolver\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"KYLINARTIFACTS_DIR": str(store)},
                                 clear=True):
                self.assertEqual(run.find_resolver(), cli)
                self.assertEqual(run.preflight_published_bytes(), cli)

    def test_resolver_is_found_through_kylin_opc_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            store = Path(tmp) / "KylinArtifacts" / "scripts"
            store.mkdir(parents=True)
            cli = store / "kyart.py"
            cli.write_text("# resolver\n", encoding="utf-8")
            with mock.patch.dict(os.environ, {"KYLIN_OPC_DIR": tmp}, clear=True):
                self.assertEqual(run.find_resolver(), cli)

    def test_missing_resolver_raises_instead_of_a_silent_green(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            with mock.patch.object(run.shutil, "which", return_value=None):
                with self.assertRaises(EnvironmentError):
                    run.preflight_published_bytes()


if __name__ == "__main__":
    unittest.main()
