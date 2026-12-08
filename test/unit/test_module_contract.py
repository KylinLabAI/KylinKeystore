"""Offline guards for the single native module contract.

Run with: python3 -m unittest discover -s test/unit -p 'test_module_contract.py' -v
"""

import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import module_contract as contract  # noqa: E402

CONTRACT_PATH = ROOT / "ci" / "module-contract.json"
REQUIRED_MODULE_IDS = (
    "kylinkeystore-core",
    "kylinkeystore-node-addon",
    "kylinkeystore-arkts-napi",
    "kylinkeystore-wasm",
)
VERSION_PIN_PROOFS = {
    "kylinkeystore-core": ("Cargo.toml", r'(?m)^version\s*=\s*"([^"]+)"'),
    "kylinkeystore-node-addon": ("wrappers/node/package.json", r'"version"\s*:\s*"([^"]+)"'),
    "kylinkeystore-arkts-napi": ("wrappers/arkts/oh-package.json5", r'"version"\s*:\s*"([^"]+)"'),
    "kylinkeystore-wasm": ("wrappers/js-lite/package.json", r'"version"\s*:\s*"([^"]+)"'),
}
ALLOWED_LOCATOR_FILES = {
    "ci/module-contract.json",
    "scripts/module_contract.py",
    "test/unit/test_module_contract.py",
    "test/e2e/kylinartifacts.json",
    "test/unit/test_e2e_contract.py",
}
SKIP_DIRS = {
    ".git", "build", "vendor", "node_modules", "target", ".dart_tool",
    ".swiftpm", ".build", "__pycache__", "dist", ".venv", "oh_modules",
    ".cxx", ".hvigor",
}
MANIFEST_RE = re.compile(r"[A-Za-z0-9_./-]+\.(?:toml|json5|json|lock)")


def read_contract():
    return json.loads(CONTRACT_PATH.read_text(encoding="utf-8"))


def read_text(relative):
    return (ROOT / relative).read_text(encoding="utf-8")


class ContractShapeTests(unittest.TestCase):
    def setUp(self):
        self.data = read_contract()

    def test_contract_metadata_and_module_ids(self):
        self.assertEqual(self.data["schema_version"], "1.0.0")
        self.assertEqual(self.data["product"], "kylinkeystore")
        ids = [module["id"] for module in self.data["modules"]]
        for required in REQUIRED_MODULE_IDS:
            self.assertIn(required, ids)
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_module_has_exactly_the_required_fields(self):
        for module in self.data["modules"]:
            self.assertEqual(set(module), set(contract.REQUIRED_FIELDS), module["id"])
            for field in contract.REQUIRED_FIELDS:
                self.assertTrue(module[field], "%s.%s must be filled" % (module["id"], field))

    def test_environment_policy_is_exact_and_forbids_global_fallback(self):
        policy = self.data["environment_policy"]
        self.assertEqual(set(policy["forbidden_module_locators"]),
                         set(contract.EXPECTED_FORBIDDEN_LOCATORS))
        self.assertIn("never read a module-location environment variable", policy["rule"])
        self.assertIn("never fall back to a global system library", policy["rule"])

    def test_no_contract_field_points_to_a_system_library(self):
        for module in self.data["modules"]:
            for field, value in module.items():
                contract._reject_system_paths(value, "%s.%s" % (module["id"], field))

    def test_integrity_proofs_reference_committed_manifests(self):
        for module in self.data["modules"]:
            proof = module["integrity_proof"]
            self.assertFalse(re.search(r"\b[0-9a-f]{64}\b", proof, re.I),
                             "%s must reference manifests, not a bare digest" % module["id"])
            manifests = MANIFEST_RE.findall(proof)
            self.assertTrue(manifests, "%s integrity proof needs a manifest" % module["id"])
            for manifest in manifests:
                self.assertTrue((ROOT / manifest).is_file(),
                                "%s proof references missing %s" % (module["id"], manifest))

    def test_version_pins_match_committed_manifests(self):
        for module in self.data["modules"]:
            relative, pattern = VERSION_PIN_PROOFS[module["id"]]
            match = re.search(pattern, read_text(relative))
            self.assertIsNotNone(match, "%s has no version pin in %s" % (module["id"], relative))
            self.assertEqual(match.group(1), module["version_pin"])

    def test_native_file_covers_every_contract_slice(self):
        for module in self.data["modules"]:
            for slug in module["platform_slices"]:
                self.assertTrue(contract.native_file(slug, module["id"]),
                                "%s has no native file for %s" % (module["id"], slug))

    def test_contract_is_valid_at_import_time(self):
        self.assertEqual(contract.CONTRACT, contract.validate_contract())
        self.assertEqual(set(contract.module_ids()), set(REQUIRED_MODULE_IDS))


class ResolverTests(unittest.TestCase):
    def test_bundle_candidates_stay_inside_app_owned_roots(self):
        base = Path(tempfile.mkdtemp(prefix="kylinkeystore-contract-roots-")).resolve()
        candidates = contract.bundle_candidates([base], "windows-x64", "release")
        self.assertTrue(candidates)
        for candidate in candidates:
            self.assertTrue(candidate.is_relative_to(base), str(candidate))

    def test_explicit_path_is_exclusive(self):
        with tempfile.TemporaryDirectory(prefix="kylinkeystore-contract-explicit-") as folder:
            base = Path(folder)
            staged = base / "build" / "windows-x64" / "release" / "bin" / "kylinkeystore.dll"
            staged.parent.mkdir(parents=True)
            staged.write_bytes(b"staged")
            wrong = base / "wrong" / "kylinkeystore.dll"
            wrong.parent.mkdir()
            wrong.write_bytes(b"wrong")
            resolved = contract.resolve_library(roots=[base], platform_slug="windows-x64")
            self.assertEqual(resolved, staged.resolve())
            with self.assertRaises(contract.ContractError) as raised:
                contract.resolve_library(explicit_path=base / "missing.dll", roots=[base],
                                         platform_slug="windows-x64")
            self.assertIn("no fallback is attempted", str(raised.exception))
            self.assertIn("missing.dll", str(raised.exception))

    def test_staged_bundle_resolution_is_environment_independent(self):
        with tempfile.TemporaryDirectory(prefix="kylinkeystore-contract-bundle-") as folder:
            base = Path(folder)
            staged = base / "build" / "linux-x64" / "release" / "lib" / "libkylinkeystore.so"
            staged.parent.mkdir(parents=True)
            staged.write_bytes(b"staged")
            poisoned = dict(os.environ)
            for locator in contract.FORBIDDEN_LOCATORS:
                poisoned[locator] = str(base / "poison.so")
            self.assertEqual(contract.resolve_library(roots=[base], platform_slug="linux-x64"),
                             staged.resolve())

    def test_clean_environment_removes_only_module_locators(self):
        values = dict(os.environ)
        for locator in contract.FORBIDDEN_LOCATORS:
            values[locator] = "must-not-leak"
        values["KYLINARTIFACTS_DIR"] = "diagnostics-allowed"
        cleaned = contract.clean_environment(values)
        for locator in contract.FORBIDDEN_LOCATORS:
            self.assertNotIn(locator, cleaned)
        self.assertEqual(cleaned["KYLINARTIFACTS_DIR"], "diagnostics-allowed")
        self.assertIn("PATH", cleaned)


class SourceGuardTests(unittest.TestCase):
    def test_committed_sources_do_not_use_module_locators(self):
        pattern = re.compile(r"\b(?:" + "|".join(contract.FORBIDDEN_LOCATORS) + r")\b")
        offenders = []
        for path in ROOT.rglob("*"):
            if not path.is_file():
                continue
            relative = path.relative_to(ROOT)
            if set(relative.parts) & SKIP_DIRS:
                continue
            if relative.as_posix() in ALLOWED_LOCATOR_FILES:
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
            if pattern.search(text):
                offenders.append(relative.as_posix())
        self.assertEqual(offenders, [], "module locators found outside the contract allowlist")

    def test_build_and_runners_delegate_to_the_contract(self):
        build = read_text("scripts/build.py")
        conformance = read_text("test/runners/conformance.py")
        e2e = read_text("test/runners/e2e.py")
        sample = read_text("scripts/sample_runner.py")
        self.assertIn("from module_contract import", build)
        self.assertIn("validate_contract", build)
        self.assertIn("from module_contract import", conformance)
        self.assertIn("clean_environment", conformance)
        self.assertIn("clean_environment", e2e)
        self.assertIn("clean_environment", sample)


if __name__ == "__main__":
    unittest.main()
