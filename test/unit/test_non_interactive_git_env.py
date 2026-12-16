"""KylinKeystore hermetic non-interactive dependency-bootstrap tests.

All I/O is hermetic (temp directories and mocked subprocesses). Coverage spans
the scoped Git env contract, redaction, lock-verified readiness failure modes,
the real build/deps/publish/E2E/pull call sites, CI wrappers and operator docs.
"""
import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))


def load(name, rel):
    spec = importlib.util.spec_from_file_location(name, ROOT / rel)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


BUILD = load("kk_build_bootstrap", "scripts/build.py")
HELPER = load("kk_with_git_env", "scripts/with_git_env.py")
RUN = load("kk_e2e_run_bootstrap", "test/e2e/scripts/run.py")
PULL = load("kk_pull_bootstrap", "scripts/pull-kylinkeystore.py")


def job_env_blocks(text):
    """YAML job-level `env:` bodies (4-space indent), not step-level ones."""
    lines = text.splitlines()
    blocks = []
    for index, line in enumerate(lines):
        if line != "    env:":
            continue
        body = []
        for following in lines[index + 1:]:
            if following.strip() and (len(following) - len(following.lstrip())) <= 4:
                break
            body.append(following)
        blocks.append("\n".join(body))
    return blocks


def step_text(text, name):
    """A named step block, stopping before the next step or job."""
    lines = text.splitlines()
    marker = "- name: %s" % name
    start = next(i for i, line in enumerate(lines) if line.strip() == marker)
    for index in range(start + 1, len(lines)):
        line = lines[index]
        indent = len(line) - len(line.lstrip())
        if line.startswith("      - ") or (line.strip() and indent <= 4):
            return "\n".join(lines[start:index])
    return "\n".join(lines[start:])


@contextmanager
def clean_git_env(**extra):
    """Isolate a test from ambient CI GIT_CONFIG_* entries and the opt-out."""
    with mock.patch.dict(os.environ, {}, clear=False):
        for key in list(os.environ):
            if key.startswith("GIT_CONFIG_") or key == "KYLIN_ALLOW_GUI_CRED":
                os.environ.pop(key, None)
        os.environ.update(extra)
        yield


class EnvTests(unittest.TestCase):
    def test_append_preserves_git_config_pairs_at_next_free_index(self):
        env = {
            "GIT_CONFIG_COUNT": "2",
            "GIT_CONFIG_KEY_0": "http.proxy",
            "GIT_CONFIG_VALUE_0": "http://proxy.invalid",
            "GIT_CONFIG_KEY_1": "https.proxy",
            "GIT_CONFIG_VALUE_1": "http://proxy.invalid",
        }
        for module in (HELPER, BUILD, RUN, PULL):
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=False)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "3")
                self.assertEqual(got["GIT_CONFIG_KEY_0"], "http.proxy")
                self.assertEqual(got["GIT_CONFIG_VALUE_0"], "http://proxy.invalid")
                self.assertEqual(got["GIT_CONFIG_KEY_1"], "https.proxy")
                self.assertEqual(got["GIT_CONFIG_VALUE_1"], "http://proxy.invalid")
                self.assertEqual(got["GIT_CONFIG_KEY_2"], "credential.helper")
                self.assertEqual(got["GIT_CONFIG_VALUE_2"], "")
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")

    def test_opt_out_only_removes_static_empty_helper(self):
        env = {
            "GIT_CONFIG_COUNT": "3",
            "GIT_CONFIG_KEY_0": "credential.helper",
            "GIT_CONFIG_VALUE_0": "",
            "GIT_CONFIG_KEY_1": "credential.helper",
            "GIT_CONFIG_VALUE_1": "manager",
            "GIT_CONFIG_KEY_2": "url.https://oauth2:REDACTED@gitee.com/.insteadOf",
            "GIT_CONFIG_VALUE_2": "https://gitee.com/",
        }
        for module in (HELPER, BUILD, RUN, PULL):
            with self.subTest(module=module.__name__):
                got = module.non_interactive_git_env(dict(env), allow_gui_cred=True)
                self.assertEqual(got["GIT_CONFIG_COUNT"], "2")
                self.assertEqual(got["GIT_CONFIG_KEY_0"], "credential.helper")
                self.assertEqual(got["GIT_CONFIG_VALUE_0"], "manager")
                self.assertIn("url.https://oauth2:REDACTED@gitee.com/.insteadOf",
                              got.values())
                self.assertEqual(got["GIT_TERMINAL_PROMPT"], "0")

    def test_ambient_opt_out_is_honored_and_can_be_overridden(self):
        with clean_git_env(**{"KYLIN_ALLOW_GUI_CRED": "1",
                              "GIT_CONFIG_COUNT": "1",
                              "GIT_CONFIG_KEY_0": "credential.helper",
                              "GIT_CONFIG_VALUE_0": ""}):
            got = HELPER.non_interactive_git_env()
            self.assertEqual(got["GIT_CONFIG_COUNT"], "0")
            self.assertNotIn("GIT_CONFIG_KEY_0", got)
            self.assertEqual(HELPER.non_interactive_git_env(
                allow_gui_cred=False)["GIT_CONFIG_KEY_0"], "credential.helper")

    def test_cli_wrapper_runs_command_with_scoped_env(self):
        with clean_git_env(), \
                mock.patch.object(HELPER.sys, "argv",
                                  ["with_git_env.py", "git", "clone", "x", "y"]), \
                mock.patch.object(HELPER.subprocess, "run",
                                  return_value=mock.Mock(returncode=7)) as proc:
            with self.assertRaises(SystemExit) as caught:
                HELPER.main()
            self.assertEqual(caught.exception.code, 7)
            env = proc.call_args.kwargs["env"]
            self.assertEqual(env["GIT_CONFIG_KEY_0"], "credential.helper")
            self.assertEqual(env["GIT_TERMINAL_PROMPT"], "0")


class RedactionTests(unittest.TestCase):
    def test_all_secret_shapes_are_masked(self):
        samples = (
            "fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed",
            "Authorization: Bearer SECRET_TOKEN",
            "AUTH=token SECRET_TOKEN",
            "authorization: Basic SECRET_TOKEN",
            '"GITHUB_TOKEN": "Bearer SECRET_TOKEN"',
            "'api_key': 'oauth SECRET_TOKEN'",
            'PASSWORD="SECRET_TOKEN"',
            "X-API-KEY: oauth SECRET_TOKEN",
            "CLIENT_SECRET=SECRET_TOKEN",
            "GITHUB_TOKEN=SECRET_TOKEN",
            "Bearer SECRET_TOKEN",
            "Basic SECRET_TOKEN",
            "token SECRET_TOKEN",
            "oauth SECRET_TOKEN",
        )
        for sample in samples:
            with self.subTest(sample=sample):
                masked = HELPER.redact_process_output(sample)
                self.assertNotIn("SECRET_TOKEN", masked)
                self.assertIn("***", masked)
        self.assertNotIn("oauth2:SECRET_TOKEN", HELPER.redact_process_output(
            "https://oauth2:SECRET_TOKEN@gitee.com/x"))

    def test_limit_applies_to_the_replayed_tail(self):
        text = "prefix " + ("x" * 300) + " TOKEN=SECRET_TOKEN"
        masked = HELPER.redact_process_output(text, limit=40)
        self.assertLessEqual(len(masked), 40)
        self.assertNotIn("SECRET_TOKEN", masked)


HOST = "darwin-arm64"
PRODUCT = "kylinkeystore"
VERSION = "v0.1.0"
SLOT = "darwin-arm64"
LANG_SLOT = "python-any"
OTHER_SLOT = "darwin-x64"
SHA = "a" * 64
OTHER_SHA = "c" * 64
INDEX_NAME = HELPER.SLOT_INDEX


class ReadyTree:
    """A temp manifest/lock/store/vendor tree that proves its committed lock."""

    def __init__(self, root):
        self.root = Path(root)
        self.meta = self.root / "meta"
        self.store = self.root / "store-root"
        self.repo = self.root / "repo"
        self.entry = self.store / "store" / PRODUCT / VERSION
        self.meta.mkdir(parents=True, exist_ok=True)
        self.repo.mkdir(parents=True, exist_ok=True)
        (self.entry / "include").mkdir(parents=True, exist_ok=True)
        (self.entry / "include" / "kylinkeystore.h").write_text("// core\n", encoding="utf-8")
        lang_dir = self.entry / "python"
        lang_dir.mkdir(parents=True, exist_ok=True)
        (lang_dir / "kylinkeystore.json").write_text("{}\n", encoding="utf-8")
        slot_dir = self.entry / "lib" / SLOT
        slot_dir.mkdir(parents=True, exist_ok=True)
        (slot_dir / "libkylinkeystore.dylib").write_text("core\n", encoding="utf-8")
        other = self.entry / "lib" / OTHER_SLOT
        other.mkdir(parents=True, exist_ok=True)
        (other / "libkylinkeystore.dylib").write_text("core\n", encoding="utf-8")
        self.write_index()
        self.write_manifest()
        self.write_lock()
        vendor = self.repo / "vendor"
        if not vendor.exists():
            vendor.mkdir()
        self.link = vendor / PRODUCT
        if self.link.is_symlink() or self.link.exists():
            self.link.unlink()
        os.symlink(self.entry, self.link)

    def write_index(self, sha=SHA):
        payload = {"slots": {SLOT: {"sha256": sha},
                             LANG_SLOT: {"sha256": SHA},
                             OTHER_SLOT: {"sha256": SHA}}}
        (self.entry / INDEX_NAME).write_text(json.dumps(payload), encoding="utf-8")

    def write_manifest(self, version=VERSION):
        payload = {"schema_version": "1.0.0", "dependencies": [{
            "product": PRODUCT, "version": version,
            "link": "vendor/%s" % PRODUCT}]}
        (self.meta / HELPER.MANIFEST_NAME).write_text(
            json.dumps(payload), encoding="utf-8")

    def write_lock(self, version=VERSION, proof_sha=SHA, proof_slot=SLOT,
                   include_proof_slot=True, include_resolved=True, slots=None):
        proof = {"sha256": proof_sha, "slots": slots or [SLOT, LANG_SLOT, OTHER_SLOT]}
        if include_proof_slot:
            proof["proof_slot"] = proof_slot
        payload = {
            "schema_version": "2.0.0",
            "dependencies": [{
                "product": PRODUCT, "version": version,
                "link": "vendor/%s" % PRODUCT, "link_mode": "softlink",
                "store_entry": "store/%s/%s" % (PRODUCT, version),
                "platforms": {HOST: proof},
            }],
        }
        if include_resolved:
            payload["resolved"] = [
                {"filename": "%s-%s-%s.tar.gz" % (PRODUCT, version, slot),
                 "platform": slot, "sha256": SHA}
                for slot in (SLOT, LANG_SLOT, OTHER_SLOT)]
        (self.meta / HELPER.LOCK_NAME).write_text(
            json.dumps(payload), encoding="utf-8")

    def readiness(self, module=HELPER):
        return module.dependency_readiness(
            manifest_path=self.meta / HELPER.MANIFEST_NAME,
            lock_path=self.meta / HELPER.LOCK_NAME,
            host=HOST, store=self.store, repo_root=self.repo)

    def action(self, force=False, skip=False, module=HELPER):
        return module.dependency_action(
            force, skip,
            manifest_path=self.meta / HELPER.MANIFEST_NAME,
            lock_path=self.meta / HELPER.LOCK_NAME,
            host=HOST, store=self.store, repo_root=self.repo)


class ReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.tree = ReadyTree(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_ready_tree_is_proven_by_helper_and_build_entry(self):
        self.assertEqual(self.tree.readiness(HELPER), (True, "ready"))
        self.assertEqual(self.tree.action(module=BUILD), ("skip", "ready"))

    def test_manifest_languages_match_kyart_frozen_plan_slots(self):
        decl = json.loads((ROOT / "test" / "e2e" / "kylinartifacts.json").read_text(
            encoding="utf-8"))
        lock = json.loads((ROOT / "test" / "e2e" / "kylinartifacts.lock").read_text(
            encoding="utf-8"))
        languages = decl["dependencies"][0]["languages"]
        wrappers = [lang + "-any" for lang in languages]
        self.assertEqual(decl["dependencies"][0].get("platform", "auto"), "auto")
        self.assertEqual(lock["dependencies"][0]["languages"], languages)
        platforms = lock["dependencies"][0]["platforms"]
        self.assertTrue(platforms)
        for host, proof in platforms.items():
            self.assertEqual(proof["slots"], [host] + wrappers)
            self.assertEqual(proof["proof_slot"], host)
        resolved = {asset["platform"] for asset in lock["resolved"]}
        union = {slot for proof in platforms.values() for slot in proof["slots"]}
        self.assertEqual(resolved, union)
        self.assertNotIn("rust-any", resolved)
        self.assertNotIn("arkts-ohos-arm64", resolved)
        for asset in lock["resolved"]:
            self.assertRegex(asset["sha256"], r"^[0-9a-f]{64}$")

    def test_alias_wrapper_slots_use_version_root_bytes(self):
        self.assertNotIn("js", HELPER.LANGUAGE_TOKENS)
        self.assertNotIn("jslite", HELPER.LANGUAGE_TOKENS)
        with tempfile.TemporaryDirectory() as tmp:
            entry = Path(tmp) / "entry"
            entry.mkdir()
            (entry / HELPER.SLOT_INDEX).write_text(json.dumps({
                "slots": {slot: {"sha256": "a" * 64}
                          for slot in ("js-any", "jslite-any")}}), encoding="utf-8")
            for slot in ("js-any", "jslite-any"):
                self.assertFalse(HELPER._slot_present(entry, slot))
                payload = entry / ("package.json" if slot == "js-any" else "index.js")
                payload.write_text("alias payload\n", encoding="utf-8")
                self.assertTrue(HELPER._slot_present(entry, slot))
                self.assertEqual(HELPER._slot_anchor(entry, slot), payload)
                payload.unlink()

    def test_legacy_lock_without_proof_slot_remains_proven(self):
        self.tree.write_lock(include_proof_slot=False, include_resolved=False)
        self.assertEqual(self.tree.readiness(), (True, "ready"))

    def test_declared_proof_slot_missing_from_index_fails_closed(self):
        self.tree.write_lock(proof_slot="wasm-any")
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("lacks declared proof slot", reason)
        self.assertIn("wasm-any", reason)

    def test_missing_manifest_lock_store_and_host_proof_fail_closed(self):
        manifest = self.tree.meta / HELPER.MANIFEST_NAME
        lock = self.tree.meta / HELPER.LOCK_NAME
        manifest.unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_manifest()
        lock.unlink()
        self.assertFalse(self.tree.readiness()[0])
        self.tree.write_lock()
        shutil.rmtree(self.tree.entry)
        self.assertFalse(self.tree.readiness()[0])
        self.tree = ReadyTree(self.tmp.name)
        payload = json.loads(lock.read_text(encoding="utf-8"))
        payload["dependencies"][0]["platforms"] = {}
        lock.write_text(json.dumps(payload), encoding="utf-8")
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("no proof for", reason)

    def test_no_declaration_is_vacuously_ready_but_malformed_or_extra_lock_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self.assertTrue(HELPER.dependency_readiness(
                manifest_path=root / "absent.json", lock_path=root / "absent.lock",
                store=root / "store", repo_root=root)[0])
            manifest = root / HELPER.MANIFEST_NAME
            manifest.write_text(json.dumps({"dependencies": []}), encoding="utf-8")
            self.assertTrue(HELPER.dependency_readiness(
                manifest_path=manifest, lock_path=root / HELPER.LOCK_NAME,
                store=root / "store", repo_root=root)[0])
            (root / HELPER.LOCK_NAME).write_text(json.dumps({
                "schema_version": "2.0.0", "dependencies": [{
                    "product": PRODUCT, "version": VERSION}]}), encoding="utf-8")
            ready, reason = HELPER.dependency_readiness(
                manifest_path=manifest, lock_path=root / HELPER.LOCK_NAME,
                store=root / "store", repo_root=root)
            self.assertFalse(ready)
            self.assertIn("lock declares dependencies", reason)

    def test_explicit_null_and_malformed_structures_fail_closed(self):
        manifest = self.tree.meta / HELPER.MANIFEST_NAME
        lock = self.tree.meta / HELPER.LOCK_NAME
        for value in (None, "not-a-list", {"product": PRODUCT}, ["not-a-dict"]):
            with self.subTest(manifest_dependencies=value):
                manifest.write_text(json.dumps({"dependencies": value}), encoding="utf-8")
                self.assertFalse(self.tree.readiness()[0])
        self.tree.write_manifest()
        for key, value in (("dependencies", None), ("resolved", None)):
            with self.subTest(lock_key=key):
                payload = json.loads(lock.read_text(encoding="utf-8"))
                payload[key] = value
                lock.write_text(json.dumps(payload), encoding="utf-8")
                ready, reason = self.tree.readiness()
                self.assertFalse(ready)
                self.assertIn("malformed", reason)
            self.tree.write_lock()
        for key, value in (("platforms", None), ("slots", None),
                           ("proof_slot", None), ("sha256", None)):
            with self.subTest(proof_key=key):
                self.tree.write_lock()
                payload = json.loads(lock.read_text(encoding="utf-8"))
                if key == "platforms":
                    payload["dependencies"][0][key] = value
                else:
                    payload["dependencies"][0]["platforms"][HOST][key] = value
                lock.write_text(json.dumps(payload), encoding="utf-8")
                ready, reason = self.tree.readiness()
                self.assertFalse(ready)
                expected = "no proof" if key == "platforms" else "proof"
                self.assertIn(expected, reason)

    def test_sha_index_bytes_and_resolved_proof_fail_closed(self):
        self.tree.write_manifest(version="v9.9.9")
        self.assertIn("manifest pins", self.tree.readiness()[1])
        self.tree.write_manifest()
        self.tree.write_lock(proof_sha=None)
        self.assertIn("no sha256", self.tree.readiness()[1])
        self.tree.write_lock()
        self.tree.write_index(sha=OTHER_SHA)
        self.assertIn("sha256 does not match", self.tree.readiness()[1])
        self.tree.write_index()
        payload = json.loads((self.tree.meta / HELPER.LOCK_NAME).read_text(encoding="utf-8"))
        payload["resolved"][0]["sha256"] = OTHER_SHA
        (self.tree.meta / HELPER.LOCK_NAME).write_text(json.dumps(payload), encoding="utf-8")
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("does not prove locked slot", reason)

    def test_slot_bytes_ignore_index_file_and_require_slot_specific_payload(self):
        slot_dir = self.tree.entry / "lib" / SLOT
        for path in slot_dir.iterdir():
            path.unlink()
        (slot_dir / INDEX_NAME).write_text("{}\n", encoding="utf-8")
        self.assertFalse(HELPER._slot_present(self.tree.entry, SLOT))
        self.assertIsNone(HELPER._slot_anchor(self.tree.entry, SLOT))
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("bytes missing", reason)
        (slot_dir / "libkylinkeystore.dylib").write_text("core\n", encoding="utf-8")
        self.tree.write_lock(slots=[SLOT, OTHER_SLOT])
        self.tree.write_index()
        other = self.tree.entry / "lib" / OTHER_SLOT
        for path in other.iterdir():
            path.unlink()
        (other / INDEX_NAME).write_text("{}\n", encoding="utf-8")
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn(OTHER_SLOT, reason)

    def test_vendor_link_provenance_ignores_index_files(self):
        self.tree.link.unlink()
        mirror = self.tree.repo / "vendor" / PRODUCT
        mirror.mkdir(parents=True)
        index_source = self.tree.entry / "include" / INDEX_NAME
        index_source.write_text("{}\n", encoding="utf-8")
        os.link(index_source, mirror / INDEX_NAME)
        ready, reason = self.tree.readiness()
        self.assertFalse(ready)
        self.assertIn("does not resolve", reason)
        shutil.rmtree(mirror)
        os.symlink(self.tree.entry, mirror)
        self.assertEqual(self.tree.readiness(), (True, "ready"))

    def test_force_skip_and_conflict_decisions(self):
        for module in (HELPER, BUILD):
            with self.subTest(module=module.__name__):
                self.assertEqual(self.tree.action(module=module), ("skip", "ready"))
                self.assertEqual(self.tree.action(force=True, module=module)[0], "install")
                self.assertEqual(self.tree.action(skip=True, module=module)[0], "skip")
                with self.assertRaises(module.ContractError):
                    self.tree.action(force=True, skip=True, module=module)
        for module in (RUN, PULL):
            with self.subTest(module=module.__name__):
                self.assertEqual(module.dependency_action(skip_install=True)[0], "skip")
                self.assertEqual(module.dependency_action(force_install=True)[0], "install")
                with self.assertRaises(module.ContractError):
                    module.dependency_action(force_install=True, skip_install=True)


class CallSiteTests(unittest.TestCase):
    def setUp(self):
        self._clean_env = clean_git_env()
        self._clean_env.__enter__()

    def tearDown(self):
        self._clean_env.__exit__(None, None, None)

    def test_build_run_scopes_and_captures_kyart_output(self):
        proc = mock.Mock(returncode=0, stdout="install "
                         "https://oauth2:SECRET_TOKEN@gitee.com/x\n", stderr="")
        with mock.patch.object(BUILD.shutil, "which", return_value="/usr/bin/python"), \
                mock.patch.object(BUILD.subprocess, "run", return_value=proc) as run_mock, \
                redirect_stdout(io.StringIO()) as stdout:
            BUILD.run([sys.executable, "scripts/kyart.py", "install", "--frozen"])
        kwargs = run_mock.call_args.kwargs
        self.assertEqual(kwargs["env"]["GIT_CONFIG_KEY_0"], "credential.helper")
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertTrue(kwargs["capture_output"])
        self.assertNotIn("SECRET_TOKEN", stdout.getvalue())
        self.assertIn("***@", stdout.getvalue())

    def test_build_run_failure_artifact_is_redacted_and_in_system_temp(self):
        proc = mock.Mock(returncode=2, stdout="fatal: Authorization: Bearer SECRET_TOKEN",
                         stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(BUILD.shutil, "which", return_value="/usr/bin/python"), \
                    mock.patch.object(BUILD.subprocess, "run", return_value=proc), \
                    mock.patch.object(BUILD.tempfile, "gettempdir", return_value=tmp), \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit):
                    BUILD.run([sys.executable, "scripts/kyart.py", "publish", "--notes", "note"],
                              display=[sys.executable, "scripts/kyart.py", "publish",
                                       "--notes", "<1-byte release note>"])
            logs = list((Path(tmp) / "KylinKeystore" / "bootstrap-logs").glob("*.log"))
            self.assertEqual([p.name for p in logs], ["kyart-publish.log"])
            body = logs[0].read_text(encoding="utf-8")
            self.assertNotIn("SECRET_TOKEN", body)
            self.assertIn("Bearer ***", body)
            self.assertNotIn("SECRET_TOKEN", stderr.getvalue())

    def test_non_kyart_run_keeps_plain_streaming_and_environment(self):
        proc = mock.Mock(returncode=0)
        with mock.patch.object(BUILD.shutil, "which", return_value="/usr/bin/python"), \
                mock.patch.object(BUILD.subprocess, "run", return_value=proc) as run_mock, \
                redirect_stdout(io.StringIO()):
            BUILD.run([sys.executable, "-c", "pass"])
        kwargs = run_mock.call_args.kwargs
        self.assertFalse(kwargs.get("capture_output", False))
        self.assertNotIn("credential.helper", str(kwargs.get("env") or {}))

    def test_deps_ready_print_skip_without_resolving_kyart_or_git(self):
        with mock.patch.object(BUILD, "dependency_action", return_value=("skip", "ready")), \
                mock.patch.object(BUILD, "kyart_cli",
                                  side_effect=AssertionError("kyart resolved")), \
                mock.patch.object(BUILD.subprocess, "run",
                                  side_effect=AssertionError("subprocess started")), \
                redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(BUILD.deps(), 0)
        self.assertIn("skip kyart install", stdout.getvalue())
        self.assertIn("kylinartifacts.lock", stdout.getvalue())

    def test_deps_restore_call_site_is_scoped_and_redacted(self):
        proc = mock.Mock(returncode=0,
                         stdout="https://oauth2:SECRET_TOKEN@gitee.com/x\n", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / "scripts" / "kyart.py"
            cli.parent.mkdir(parents=True)
            cli.write_text("pass\n", encoding="utf-8")
            with mock.patch.object(BUILD, "dependency_action",
                                   return_value=("install", "unit-unready")), \
                    mock.patch.object(BUILD, "kyart_cli", return_value=(Path(tmp), cli)), \
                    mock.patch.object(BUILD.subprocess, "run", return_value=proc) as run_mock, \
                    redirect_stdout(io.StringIO()) as stdout:
                self.assertEqual(BUILD.deps(strict=True), 0)
            argv = run_mock.call_args.args[0]
            self.assertIn("install", argv)
            self.assertIn("--frozen", argv)
            self.assertEqual(run_mock.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")
            self.assertNotIn("SECRET_TOKEN", stdout.getvalue())
            self.assertIn("***@", stdout.getvalue())

    def test_publish_call_site_is_scoped_and_redacted(self):
        proc = mock.Mock(returncode=0,
                         stdout="https://oauth2:SECRET_TOKEN@gitee.com/x\n", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            dist = Path(tmp) / "dist"
            dist.mkdir()
            (dist / "kylinkeystore-v0.1.0-darwin-x64.tar.gz").write_bytes(b"asset\n")
            patches = (
                mock.patch.object(BUILD, "DIST_ROOT", dist),
                mock.patch.object(BUILD, "resolve_version", return_value="v0.1.0"),
                mock.patch.object(BUILD, "EXPECTED_RELEASE_SLOTS", ("darwin-x64",)),
                mock.patch.object(BUILD, "read_release_notes", return_value=("note", "tag")),
                mock.patch.object(BUILD, "_assert_thin"),
                mock.patch.object(BUILD, "_assert_sample_matrix"),
                mock.patch.object(BUILD, "_assert_release_integrity"),
                mock.patch.object(BUILD, "kyart_cli",
                                  return_value=(Path(tmp), Path(tmp) / "scripts/kyart.py")),
            )
            entered = [patcher.__enter__() for patcher in patches]
            try:
                with mock.patch.object(BUILD.subprocess, "run", return_value=proc) as run_mock, \
                        redirect_stdout(io.StringIO()) as stdout:
                    args = argparse.Namespace(version="v0.1.0", strict=False,
                                              kylinartifacts_dir=None, notes_file="",
                                              e2e=False, force_install=False,
                                              skip_install=False)
                    BUILD.cmd_publish(args)
            finally:
                for patcher in reversed(patches):
                    patcher.__exit__(None, None, None)
            self.assertEqual(len(entered), len(patches))
            argv = run_mock.call_args.args[0]
            self.assertIn("publish", argv)
            self.assertEqual(run_mock.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")
            self.assertNotIn("SECRET_TOKEN", stdout.getvalue())
            self.assertIn("***@", stdout.getvalue())

    def test_e2e_restore_call_site_is_scoped_and_redacted(self):
        proc = mock.Mock(returncode=0,
                         stdout="https://oauth2:SECRET_TOKEN@gitee.com/x\n", stderr="")
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(RUN.tempfile, "gettempdir", return_value=tmp), \
                mock.patch.object(RUN, "kyart_command",
                                  return_value=[sys.executable, "kyart.py"]), \
                mock.patch.object(RUN.subprocess, "run", return_value=proc) as run_mock, \
                redirect_stdout(io.StringIO()) as stdout:
            self.assertEqual(RUN.restore_published_bytes(VERSION, False, "unit-unready"), 0)
        kwargs = run_mock.call_args.kwargs
        self.assertEqual(kwargs["env"]["GIT_CONFIG_KEY_0"], "credential.helper")
        self.assertEqual(kwargs["env"]["GIT_TERMINAL_PROMPT"], "0")
        self.assertIn("--frozen", run_mock.call_args.args[0])
        self.assertNotIn("SECRET_TOKEN", stdout.getvalue())
        self.assertIn("***@", stdout.getvalue())

    def test_e2e_ready_tree_skips_kyart_and_git_entirely(self):
        with tempfile.TemporaryDirectory() as tmp, \
                mock.patch.object(RUN, "dependency_action",
                                  return_value=("skip", "ready")), \
                mock.patch.object(RUN, "kyart_command",
                                  side_effect=AssertionError("kyart resolved")), \
                mock.patch.object(RUN.subprocess, "run",
                                  side_effect=AssertionError("subprocess started")), \
                redirect_stdout(io.StringIO()) as stdout:
            rc = RUN.main(["--app", "sampleMacNodeTest", "--results-dir", tmp])
        self.assertEqual(rc, 0, stdout.getvalue())
        self.assertIn("skip kyart install", stdout.getvalue())

    def test_e2e_conflicting_flags_fail_before_app_selection(self):
        with redirect_stderr(io.StringIO()) as stderr:
            rc = RUN.main(["--app", "notACell", "--force-install", "--skip-install"])
        self.assertEqual(rc, 2)
        self.assertIn("mutually exclusive", stderr.getvalue())

    def test_pull_restore_call_site_is_scoped_and_redacted(self):
        proc = mock.Mock(returncode=0,
                         stdout="https://oauth2:SECRET_TOKEN@gitee.com/x\n", stderr="")
        with tempfile.TemporaryDirectory() as tmp:
            cli = Path(tmp) / "scripts" / "kyart.py"
            cli.parent.mkdir(parents=True)
            cli.write_text("pass\n", encoding="utf-8")
            argv = ["pull-kylinkeystore.py", "--kylinartifacts-dir", tmp, "--frozen"]
            with mock.patch.object(PULL.Path, "cwd", return_value=Path(tmp)), \
                    mock.patch.object(PULL.sys, "argv", argv), \
                    mock.patch.object(PULL, "dependency_action",
                                      return_value=("install", "unit-unready")), \
                    mock.patch.object(PULL, "resolve_kyart", return_value=cli), \
                    mock.patch.object(PULL.subprocess, "run", return_value=proc) as run_mock, \
                    redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO()):
                self.assertEqual(PULL.main(), 0)
            argv_used = run_mock.call_args.args[0]
            self.assertIn("install", argv_used)
            self.assertIn("--frozen", argv_used)
            self.assertEqual(run_mock.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                             "credential.helper")

    def test_pull_git_clone_is_scoped_and_never_leaks_stderr(self):
        with tempfile.TemporaryDirectory() as tmp:
            proc = mock.Mock(returncode=1,
                             stderr="fatal: https://oauth2:SECRET_TOKEN@gitee.com/x failed")
            with mock.patch.object(PULL.Path, "cwd", return_value=Path(tmp)), \
                    mock.patch.object(PULL.shutil, "which", return_value="/usr/bin/git"), \
                    mock.patch.object(PULL.subprocess, "run", return_value=proc) as run_mock, \
                    redirect_stderr(io.StringIO()) as stderr:
                self.assertIsNone(PULL.resolve_kyart(None))
        self.assertEqual(run_mock.call_args.kwargs["env"]["GIT_CONFIG_KEY_0"],
                         "credential.helper")
        self.assertNotIn("SECRET_TOKEN", stderr.getvalue())

    def test_unit_gate_is_wired_and_missing_gate_fails_loud(self):
        args = argparse.Namespace(lang="none", strict=False, platform="auto",
                                  allow_cross=False, config="release", version="v0.1.0",
                                  force_install=False, skip_install=False, e2e=False,
                                  app="", negative_missing_lib=False)
        with mock.patch.object(BUILD, "run_hermetic_unit_gate") as gate, \
                mock.patch.object(BUILD, "restore_declared_dependencies"), \
                mock.patch.object(BUILD, "select_langs", return_value=[]), \
                mock.patch.object(BUILD, "resolve_platform", return_value="darwin-arm64"), \
                mock.patch.object(BUILD, "ensure_layout", return_value=Path("unused")), \
                mock.patch.object(BUILD, "resolve_version", return_value="v0.1.0"), \
                mock.patch.object(BUILD, "run"), \
                redirect_stdout(io.StringIO()):
            self.assertEqual(BUILD.cmd_test(args), 0)
        gate.assert_called_once_with()
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(BUILD, "REPO_ROOT", Path(tmp)), \
                    redirect_stderr(io.StringIO()) as stderr:
                with self.assertRaises(SystemExit):
                    BUILD.run_hermetic_unit_gate()
            self.assertIn("missing committed hermetic unit gate", stderr.getvalue())

    def test_main_rejects_conflicting_flags_before_dispatch(self):
        with mock.patch.object(BUILD.sys, "argv",
                               ["build.py", "deps", "--force-install", "--skip-install"]), \
                redirect_stderr(io.StringIO()) as stderr:
            with self.assertRaises(SystemExit):
                BUILD.main()
        self.assertIn("mutually exclusive", stderr.getvalue())


class ContractTests(unittest.TestCase):
    WORKFLOWS = (
        ".github/workflows/ci.yml",
        ".github/workflows/release.yml",
        ".woodpecker/ci-hub.yaml",
        ".woodpecker/release-hub.yaml",
    )

    def test_ci_git_steps_use_wrapper_and_keep_token_injection(self):
        for rel in self.WORKFLOWS:
            text = (ROOT / rel).read_text(encoding="utf-8")
            with self.subTest(path=rel):
                clone_lines = [line for line in text.splitlines() if "git clone" in line]
                self.assertTrue(clone_lines)
                for line in clone_lines:
                    self.assertIn("with_git_env.py", line)
                    self.assertNotIn("x-access-token:", line)
                self.assertNotIn("git config --global credential.helper", text)
        for rel in self.WORKFLOWS[:2]:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("GH_TOKEN", text)
            self.assertNotIn("GITEE_RELEASE_TOKEN", text)
        for rel in self.WORKFLOWS[2:]:
            text = (ROOT / rel).read_text(encoding="utf-8")
            self.assertIn("GITEE_RELEASE_TOKEN", text)
            self.assertRegex(text, r"GIT_CONFIG_KEY_2=.*insteadOf")

    def test_github_clone_step_opt_out_is_step_scoped(self):
        marker = "- name: Checkout KylinArtifacts tooling outside the worktree"
        for rel in self.WORKFLOWS[:2]:
            text = (ROOT / rel).read_text(encoding="utf-8")
            step = text.split(marker, 1)[1].split("- name:", 1)[0]
            self.assertIn("KYLIN_ALLOW_GUI_CRED: '1'", step)
            self.assertIn("gh auth setup-git", step)
            self.assertIn("with_git_env.py git clone", step)

    def test_python_kyart_steps_pin_temp_in_step_env_not_job_env(self):
        cases = (
            (".github/workflows/ci.yml",
             "Publish to KylinArtifacts (internal QA channel)"),
            (".github/workflows/release.yml",
             "Publish every asset to KylinArtifacts (script-owned)"),
            (".github/workflows/e2e-cadence.yml",
             "Candidate full matrix against published bytes"),
            (".github/workflows/e2e-cadence.yml",
             "Nightly real-device and dual-architecture matrix"),
            (".github/workflows/e2e-cadence.yml",
             "Official-bytes smoke on the delivered arm64 slice"),
        )
        for rel, name in cases:
            text = (ROOT / rel).read_text(encoding="utf-8")
            job_env = "\n".join(job_env_blocks(text))
            self.assertNotIn("TMPDIR: ${{ runner.temp }}", job_env, rel)
            self.assertNotIn("TEMP: ${{ runner.temp }}", job_env, rel)
            self.assertNotIn("TMP: ${{ runner.temp }}", job_env, rel)
            body = step_text(text, name)
            self.assertIn("env:", body, (rel, name))
            for key in ("TMPDIR", "TEMP", "TMP"):
                self.assertIn("%s: ${{ runner.temp }}" % key, body, (rel, name))

    def test_e2e_cadence_collects_kyart_log(self):
        text = (ROOT / ".github" / "workflows" / "e2e-cadence.yml").read_text(
            encoding="utf-8")
        path = "${{ runner.temp }}/KylinKeystore/e2e-logs/kyart-install.log"
        self.assertEqual(text.count(path), 3)

    def test_operator_docs_state_the_contract_with_correct_link_depth(self):
        scripts = (ROOT / "scripts" / "README.md").read_text(encoding="utf-8")
        suite = (ROOT / "test" / "README.md").read_text(encoding="utf-8")
        e2e = (ROOT / "test" / "e2e" / "README.md").read_text(encoding="utf-8")
        self.assertIn("KYLIN_ALLOW_GUI_CRED=1", scripts)
        self.assertIn("--force-install", scripts)
        self.assertIn("--skip-install", scripts)
        self.assertIn("skip kyart install", scripts)
        self.assertIn("[non-interactive dependency bootstrap best practice]("
                      "../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/"
                      "non-interactive-dependency-bootstrap-keychain-popups.md)", scripts)
        self.assertIn("test/unit/test_non_interactive_git_env.py", suite)
        for token in ("--force-install", "--skip-install", "no KyArt or Git invocation"):
            self.assertIn(token, e2e)
        self.assertIn("[non-interactive dependency bootstrap best practice]("
                      "../../../../../KylinLab.OPC/KylinLab.OPC.Engineering/best_practice/"
                      "non-interactive-dependency-bootstrap-keychain-popups.md)", e2e)


if __name__ == "__main__":
    unittest.main()
