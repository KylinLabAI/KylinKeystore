#!/usr/bin/env python3
"""Materialize the published KylinKeystore native library via `kyart install`.

This repo is the PRODUCER of `kylinkeystore`, but its own wrappers, examples
and cross-language conformance tests link the same prebuilt binary a consumer
would (plan §8: "预编译库 + 胶水接入"). This script is the only place the
product name is hard-coded; devs and CI run it, never `kyart` flags by hand. It:

  1. Resolves the KylinArtifacts CLI (`kyart`). Resolution order (no
     package-manager install): --kylinartifacts-dir > KYLINARTIFACTS_DIR >
     $KYLIN_OPC_DIR/KylinArtifacts > auto-provisioned
     `<repo>/.cache/kylinartifacts`.
  2. Proves local readiness from the committed E2E declaration/lock before any
     KyArt or Git process is resolved. A proven tree skips restore; an explicit
     `--force-install` restores anyway and `--skip-install` is a hard override.
  3. Installs it: `kyart install` (non-frozen, per-platform) for dev, or
     `kyart install --frozen` under --frozen (single-platform CI: strict). The
     child process gets a process-scoped empty Git credential helper, captured
     output, redacted replay and a system-temp failure artifact.
  4. Prints the app-owned bundle path where the dependency was linked. Wrappers
     and `test/` runners resolve modules relative to that bundle, not from an
     environment contract.

Verification (sha256, fail-closed) is built into kyart; this script never
re-implements it. Run from the repo root.
"""
import argparse
import importlib.util
import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

SCRIPTS_DIR = Path(__file__).resolve().parent
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))
from with_git_env import (  # noqa: E402 — TODO-027 scoped non-interactive bootstrap
    ContractError,
    non_interactive_git_env,
    redact_process_output,
)

# GitHub-hosted CI runners reach GitHub reliably; gitee can be blocked there.
# Mirror the publish job's `KYLINARTIFACTS_REPO` default (KylinLabAI/KylinArtifacts).
KYLINARTIFACTS_REPO = "https://github.com/KylinLabAI/KylinArtifacts.git"
MANIFEST_SCHEMA_VERSION = "1.0.0"
GIT_OPT_OUT = "KYLIN_ALLOW_GUI_CRED"

# Defaults — override per repo or via CLI.
PRODUCT = "kylinkeystore"
VERSION = "v0.1.0"
LINK_DIR = Path("vendor") / "kylinkeystore"  # DEFAULT_LINK_DIR in kyart is "vendor"


def log(msg):
    print("[pull-kylinkeystore] " + str(msg), file=sys.stderr)


def _failure_log_path():
    return (Path(tempfile.gettempdir()) / "KylinKeystore" / "bootstrap-logs"
            / "pull-kylinkeystore-install.log")


def _annotate_failure(path, decision, reason, detail, returncode):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    allow_gui = os.environ.get(GIT_OPT_OUT) == "1"
    credential = ("gui_cred_helper=opt-out (%s=1; only static empty helpers removed)"
                  % GIT_OPT_OUT if allow_gui else
                  "gui_cred_helper=disabled (empty credential.helper)")
    path.write_text(
        "[decision] action=%s reason=%s\n[credential] %s\n[command] kyart install\n"
        "[diagnostic] %s\n[outcome] exit=%s\n"
        % (decision, reason, credential, detail or "no diagnostic", returncode),
        encoding="utf-8")


def dependency_readiness(repo_root):
    """Prove readiness from the committed E2E lock, not a generated root lock.

    KyArt writes a root `kylinartifacts.lock` that does not carry the readiness
    proof fields. The committed E2E lock is the auditable pin; the root manifest
    must agree with it before a warm tree may skip.
    """
    root = Path(repo_root)
    runner_path = root / "test" / "e2e" / "scripts" / "run.py"
    if not runner_path.is_file():
        return False, "E2E dependency gate unavailable"
    manifest_path = root / "kylinartifacts.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        declared = [d for d in (manifest.get("dependencies") or [])
                    if isinstance(d, dict)]
        pinned = {str(d.get("product")): str(d.get("version") or "")
                  for d in declared if d.get("product")}
    except (OSError, ValueError, AttributeError):
        return False, "root kylinartifacts.json is missing or unreadable"
    expected = pinned.get(PRODUCT, "")
    if not expected:
        return False, "the root manifest does not declare %s" % PRODUCT
    lock_path = runner_path.parent.parent / "kylinartifacts.lock"
    try:
        committed = json.loads(lock_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False, "the committed E2E lock is missing or unreadable"
    if str(committed.get("product") or "") != PRODUCT:
        return False, "the committed E2E lock is for %r, not %s" % (
            committed.get("product"), PRODUCT)
    if str(committed.get("version") or "") != expected:
        return False, "root manifest pins %s but the committed E2E lock pins %s" % (
            expected, committed.get("version"))
    proof_entries = [d for d in (committed.get("dependencies") or [])
                     if isinstance(d, dict)]
    if not any(str(d.get("product")) == PRODUCT and str(d.get("version")) == expected
               for d in proof_entries):
        return False, "the committed E2E lock has no proof for %s %s" % (
            PRODUCT, expected)
    spec = importlib.util.spec_from_file_location("kylinkeystore_e2e_gate", runner_path)
    runner = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(runner)
    return runner.dependency_readiness(suite=runner_path.parent.parent,
                                       host_platform=runner.HOST_PLATFORM,
                                       store=None, repo_root=root)


def dependency_action(force_install=False, skip_install=False, repo_root=None):
    """(action, reason) — fail closed on conflict; skip only on explicit/proven ready."""
    if force_install and skip_install:
        raise ContractError("--force-install and --skip-install are mutually exclusive")
    if skip_install:
        return "skip", "--skip-install (hard override, no readiness gate)"
    if force_install:
        return "install", "--force-install (restore even when ready)"
    ready, reason = dependency_readiness(repo_root or Path.cwd())
    return ("skip" if ready else "install"), reason


def resolve_kyart(explicit_dir):
    """Return the path to scripts/kyart.py or None."""
    candidates = []
    if explicit_dir:
        candidates.append(Path(explicit_dir))
    env = os.environ.get("KYLINARTIFACTS_DIR", "").strip()
    if env:
        candidates.append(Path(env))
    opc = os.environ.get("KYLIN_OPC_DIR", "").strip()
    if opc:
        candidates.append(Path(opc) / "KylinArtifacts")
    for base in candidates:
        cli = base / "scripts" / "kyart.py"
        if cli.is_file():
            return cli
    # Auto-provision into <repo>/.cache/kylinartifacts.
    dest = Path.cwd() / ".cache" / "kylinartifacts"
    cli = dest / "scripts" / "kyart.py"
    if cli.is_file():
        return cli
    if not shutil.which("git"):
        return None
    dest.parent.mkdir(parents=True, exist_ok=True)
    log("provisioning KylinArtifacts tooling -> %s" % dest)
    r = subprocess.run(
        ["git", "clone", "--depth", "1", KYLINARTIFACTS_REPO, str(dest)],
        capture_output=True, text=True, errors="replace", check=False,
        env=non_interactive_git_env())
    if r.returncode != 0:
        log("git clone failed: " + redact_process_output(r.stderr or "").strip())
        return None
    return cli if cli.is_file() else None


def ensure_manifest(repo_root, product, version, platform):
    """Write/merge the DIRECT dependency into kylinartifacts.json.

    `platform` is the SLOT the consumer wants (kyart's per-dependency pull
    policy). It must be written explicitly for a mobile consumer: kyart's
    default `auto` resolves the HOST (darwin-arm64 on a Mac building for iOS),
    which is the wrong slice for an iOS/Android app.
    """
    path = repo_root / "kylinartifacts.json"
    data = {"schema_version": MANIFEST_SCHEMA_VERSION, "dependencies": []}
    if path.is_file():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            log("WARNING: %s is not valid JSON; leaving it untouched" % path)
            return
        if not isinstance(data.get("dependencies"), list):
            data["dependencies"] = []
        if "schema_version" not in data:
            data["schema_version"] = MANIFEST_SCHEMA_VERSION
    for d in data["dependencies"]:
        if isinstance(d, dict) and d.get("product") == product:
            # The committed manifest is the source of truth (version / link /
            # languages). Leave it COMPLETELY alone -- this script must never
            # re-declare it, or a stale pin here silently overrides the repo and
            # breaks the build once that release is gone.
            if platform != "auto" and d.get("platform", "auto") != platform:
                # Fail instead of warning: continuing would install the committed
                # slice, which is precisely the WRONG artifact for a mobile
                # consumer who asked for `ios-arm64` / `android-arm64`.
                raise SystemExit(
                    "[pull-kylinkeystore] ERROR: %s already declares platform=%r; "
                    "refusing to install the requested %r slice. Edit the committed "
                    "declaration by hand." % (path, d.get("platform", "auto"), platform))
            return
    # Not declared yet: pin the caller's version so a WARM tree can prove
    # readiness against the committed E2E lock on the next run.
    dep = {"product": product, "version": version, "platform": platform}
    data["dependencies"].append(dep)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    log("declared %s@%s in %s" % (product, version, path))


def install_published_bytes(kyart, args, reason):
    """Run the restore with a scoped Git env and sanitized output replay."""
    cmd = [sys.executable, str(kyart), "install"]
    if args.frozen:
        cmd.append("--frozen")
    allow_gui = os.environ.get(GIT_OPT_OUT) == "1"
    credential = ("gui_cred_helper=opt-out (%s=1; only static empty helpers removed)"
                  % GIT_OPT_OUT if allow_gui else
                  "gui_cred_helper=disabled (empty credential.helper)")
    log("git credential helper scoped to this process (%s)" % credential)
    log("running: " + redact_process_output(" ".join(cmd)))
    r = subprocess.run(cmd, check=False, env=non_interactive_git_env(),
                       capture_output=True, text=True, errors="replace")
    safe_output = redact_process_output(
        "\n".join(part for part in (r.stderr, r.stdout) if part), limit=1000000)
    failure_log = _failure_log_path()
    if r.returncode != 0:
        _annotate_failure(failure_log, "install", reason, safe_output, r.returncode)
    if safe_output:
        sys.stdout.write(safe_output + "\n")
        sys.stdout.flush()
    if r.returncode != 0:
        log("ERROR: kyart failed (exit %d); sanitized diagnostic: %s"
            % (r.returncode, failure_log))
        return r.returncode
    return 0


def main():
    ap = argparse.ArgumentParser(description="Consume the KylinKeystore SDK via kyart.")
    ap.add_argument("--product", default=PRODUCT)
    ap.add_argument("--version", default=VERSION)
    ap.add_argument("--kylinartifacts-dir")
    ap.add_argument("--platform", default="auto",
                    help="target SLOT (ios-arm64 / android-arm64 / any / host "
                         "os-arch). `auto` (default) resolves the host; mobile "
                         "consumers MUST pin the mobile slice explicitly.")
    ap.add_argument("--frozen", action="store_true",
                    help="CI: run `kyart install --frozen` (strict, lock-pinned)")
    ap.add_argument("--force-install", action="store_true",
                    help="restore even when the committed lock proof says ready")
    ap.add_argument("--skip-install", action="store_true",
                    help="hard no-restore override (no readiness gate)")
    args = ap.parse_args()

    if args.force_install and args.skip_install:
        log("ERROR: --force-install and --skip-install are mutually exclusive")
        return 2

    repo_root = Path.cwd()
    try:
        action, reason = dependency_action(args.force_install, args.skip_install,
                                           repo_root)
    except ContractError as exc:
        log("ERROR: " + str(exc))
        return 2
    if action == "skip":
        if args.skip_install:
            log("kyart install skipped by explicit --skip-install (no readiness gate)")
        else:
            log("deps already satisfy %s; skip kyart install (%s)"
                % ("test/e2e/kylinartifacts.lock", reason))
        log("binary ready in the app-owned bundle at %s" % (repo_root / LINK_DIR).resolve())
        print(str((repo_root / LINK_DIR).resolve()))
        return 0

    kyart = resolve_kyart(args.kylinartifacts_dir)
    if kyart is None:
        log("ERROR: KylinArtifacts CLI (kyart) not found. Set --kylinartifacts-dir, "
            "KYLINARTIFACTS_DIR, or KYLIN_OPC_DIR; git is required to auto-provision.")
        return 2

    ensure_manifest(repo_root, args.product, args.version, args.platform)
    rc = install_published_bytes(kyart, args, reason)
    if rc != 0:
        return rc

    link = Path(LINK_DIR)
    log("binary ready in the app-owned bundle at %s" % link.resolve())
    print(str(link.resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
