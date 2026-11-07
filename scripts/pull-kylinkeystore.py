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
  2. Ensures the dependency is declared in the repo's `kylinartifacts.json`
     (schema_version + dependencies), so the intent is committed.
  3. Installs it: `kyart install` (non-frozen, per-platform) for dev, or
     `kyart install --frozen` under --frozen (single-platform CI: strict). The
     install resolves the dependency closure and links the package into
     `vendor/kylinkeystore/`, writing `kylinartifacts.lock`.
  4. Prints the env contract (`export KYLINKEYSTORE_DIR=...`) that the wrappers
     and `test/` runners use to find the cdylib and the C-ABI header.

Verification (sha256, fail-closed) is built into kyart; this script never
re-implements it. Run from the repo root.
"""
import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

# GitHub-hosted CI runners reach GitHub reliably; gitee can be blocked there.
# Mirror the publish job's `KYLINARTIFACTS_REPO` default (KylinLabAI/KylinArtifacts).
KYLINARTIFACTS_REPO = "https://github.com/KylinLabAI/KylinArtifacts.git"
MANIFEST_SCHEMA_VERSION = "1.0.0"

# Defaults — override per repo or via CLI.
PRODUCT = "kylinkeystore"
VERSION = "v0.1.0"
LINK_DIR = Path("vendor") / "kylinkeystore"  # DEFAULT_LINK_DIR in kyart is "vendor"


def log(msg):
    print("[pull-kylinkeystore] " + str(msg), file=sys.stderr)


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
        capture_output=True, text=True, check=False)
    if r.returncode != 0:
        log("git clone failed: " + (r.stderr or "").strip())
        return None
    return cli if cli.is_file() else None


def ensure_manifest(repo_root, product, version, platform):
    """Write/merge the DIRECT dependency into kylinartifacts.json.

    `platform` is the SLOT the consumer wants (kyart's per-dependency pull
    policy). It must be written explicitly for a mobile consumer: kyart's
    default `auto` resolves the HOST (`darwin-arm64` on a Mac building for iOS),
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
    # Not declared yet: add it WITHOUT a version, so kyart resolves the latest
    # published release instead of a stale hardcoded pin.
    dep = {"product": product, "platform": platform}
    data["dependencies"].append(dep)
    path.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8")
    log("declared %s@%s in %s" % (product, version, path))


def env_var_for(product):
    """KYLINKEYSTORE_DIR-style contract name from a product slug."""
    return (product.replace("-", "").upper() + "_DIR")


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
    args = ap.parse_args()

    repo_root = Path.cwd()
    kyart = resolve_kyart(args.kylinartifacts_dir)
    if kyart is None:
        log("ERROR: KylinArtifacts CLI (kyart) not found. Set --kylinartifacts-dir, "
            "KYLINARTIFACTS_DIR, or KYLIN_OPC_DIR; git is required to auto-provision.")
        return 2

    ensure_manifest(repo_root, args.product, args.version, args.platform)

    if args.frozen:
        cmd = [sys.executable, str(kyart), "install", "--frozen"]
    else:
        cmd = [sys.executable, str(kyart), "install"]
    log("running: " + " ".join(cmd))
    r = subprocess.run(cmd, check=False)
    if r.returncode != 0:
        log("ERROR: kyart failed (exit %d)" % r.returncode)
        return r.returncode

    contract = env_var_for(args.product)
    link = Path(LINK_DIR)
    log("binary ready at %s — load it via: export %s=%s" % (link, contract, link))
    print("export %s=%s" % (contract, link.resolve()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
