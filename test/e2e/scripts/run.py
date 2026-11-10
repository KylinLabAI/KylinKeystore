#!/usr/bin/env python3
"""Internal E2E helper: launch selected consumer apps and collect their results.

Called only by ``scripts/build.py build --e2e`` / ``test --e2e``. It is not a
second build entry point and is never invoked from CI YAML directly.
"""

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
from canonical_json import canonical_bytes, read_json, write_canonical  # noqa: E402

EXIT_OK = 0
EXIT_FUNCTIONAL = 1
EXIT_ENVIRONMENT = 2
VERSION_RE = re.compile(r"^v\d+(?:\.\d+)*(?:-rc\d+)?$")


def default_results_dir():
    """Runtime artifacts go to the system temp folder, never into the repo tree."""
    return Path(os.environ.get("KYLINKEYSTORE_E2E_RESULTS")
                or (Path(tempfile.gettempdir()) / "kylinkeystore" / "e2e-results"))


def validate_declaration():
    decl = read_json(ROOT / "kylinartifacts.json")
    lock = read_json(ROOT / "kylinartifacts.lock")
    if decl["product"] != lock["product"] or decl["version"] != lock["version"]:
        raise ValueError("declaration and lock disagree on product/version")
    if lock.get("resolution") != "frozen":
        raise ValueError("the committed lock must resolve in frozen mode")
    if "auto" in json.dumps(decl):
        raise ValueError("'auto' must never be committed in the declaration")
    # Scan the resolved fields, not the `forbid` list itself — that list names
    # the very tokens we are looking for and would otherwise self-match.
    scanned = dict(decl)
    scanned["policy"] = {k: v for k, v in decl["policy"].items() if k != "forbid"}
    for token in decl["policy"]["forbid"]:
        if token in json.dumps(scanned):
            raise ValueError("declaration contains forbidden local reference %r" % token)
    return decl, lock


def validate_entrypoint(app):
    """Shared guard for both the build-only and the real run path."""
    entry = app["entrypoint"]
    if not entry.startswith("apps/") or ".." in entry:
        raise ValueError("cell %s has a non-local entrypoint %r" % (app["name"], entry))
    for token in ("core/", "wrappers/", "build/", "vendor/"):
        if token in entry:
            raise ValueError("cell %s resolves a repo-local path" % app["name"])
    return ROOT / entry


def select_apps(app="", platform="auto", lang="all", negative=False):
    apps = read_json(ROOT / "apps" / "matrix.json")["apps"]
    if app:
        apps = [a for a in apps if a["name"] == app]
    if platform and platform != "auto":
        apps = [a for a in apps
                if platform in a.get("platforms", [a["platform"]])]
    if lang and lang != "all":
        apps = [a for a in apps if a["language"].lower() == lang.lower()]
    if negative:
        # C08 is only runnable on cells with an explicit library-path override.
        apps = [a for a in apps if a.get("negative_missing_lib")]
    if not apps:
        raise ValueError("no E2E cell matched the selection "
                         "(app=%r platform=%r lang=%r negative=%r); a missing cell "
                         "is never a green run" % (app, platform, lang, negative))
    return apps


def find_resolver():
    """Locate the published-bytes resolver using the repo's own resolution chain.

    Mirrors `scripts/build.py::kyart_cli()`: explicit KYLINARTIFACTS_DIR, then
    the KYLIN_OPC_DIR sibling checkout, then the auto-provisioned cache, then a
    `kyart` executable on PATH. This helper never guesses a single layout.
    """
    repo_root = ROOT.parents[1]
    candidates = []
    if os.environ.get("KYLINARTIFACTS_DIR"):
        candidates.append(Path(os.environ["KYLINARTIFACTS_DIR"]) / "scripts" / "kyart.py")
    if os.environ.get("KYLIN_OPC_DIR"):
        candidates.append(Path(os.environ["KYLIN_OPC_DIR"]) / "KylinArtifacts"
                          / "scripts" / "kyart.py")
    candidates.append(repo_root / "build" / ".cache" / "kylinartifacts"
                      / "scripts" / "kyart.py")
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    on_path = shutil.which("kyart")
    return Path(on_path) if on_path else None


def preflight_published_bytes():
    """Fail closed when the resolver for published bytes is unavailable.

    E2E evidence comes only from published artifacts resolved with
    `kyart install --frozen`. This helper does NOT reimplement the store CLI;
    it refuses the run entirely (strict or not) when that CLI cannot be found,
    so a run without published bytes can never masquerade as release evidence.
    """
    cli = find_resolver()
    if cli:
        return cli
    raise EnvironmentError(
        "published-bytes resolver unavailable: point KYLINARTIFACTS_DIR at a "
        "KylinArtifacts checkout exposing scripts/kyart.py (or set "
        "KYLIN_OPC_DIR / provision the cache / put kyart on PATH). `test --e2e` "
        "consumes published bytes only, never core/ wrappers/ build/ or -dev links")


def build_only(apps, lock, strict):
    """Validate the declaration, lock and every selected cell without running anything."""
    for a in apps:
        validate_entrypoint(a)
    print("e2e build: %d cell(s) validated against lock v%d (%s %s)"
          % (len(apps), lock["lock_version"], lock["product"], lock["version"]))
    for a in apps:
        print("  [cell] %-26s %-14s %s" % (a["name"], a["platform"], a["language"]))
    missing = [a["name"] for a in apps if not validate_entrypoint(a).is_file()]
    if missing:
        print("  note: %d cell(s) have no consumer project committed yet: %s"
              % (len(missing), ", ".join(missing)))
        if strict:
            print("Error: --strict: consumer app sources not present: %s"
                  % ", ".join(missing), file=sys.stderr)
            return EXIT_ENVIRONMENT
    return EXIT_OK


def run_app(app, args, decl):
    entry = validate_entrypoint(app)
    if not entry.is_file():
        if args.strict:
            print("Error: cell %s has no consumer project at %s" % (app["name"], entry),
                  file=sys.stderr)
            return EXIT_ENVIRONMENT
        print("  skip [%s]: consumer project not present on this host" % app["name"])
        return None

    results_dir = Path(args.results_dir).resolve()
    results_dir.mkdir(parents=True, exist_ok=True)
    out = results_dir / (app["name"] + ".json")
    env_out = results_dir / (app["name"] + ".env.json")
    cmd = [str(entry),
           "--cases", str(ROOT / "cases" / "v1.json"),
           "--out", str(out),
           "--env-out", str(env_out)]
    if args.negative_missing_lib:
        cmd.append("--negative-missing-lib")

    print("  run  [%s]: %s" % (app["name"], " ".join(cmd[1:])))
    proc = subprocess.run(cmd, cwd=str(entry.parent), check=False)
    if proc.returncode == EXIT_ENVIRONMENT or proc.returncode not in (EXIT_OK, EXIT_FUNCTIONAL):
        print("Error: cell %s exited %d (environment/setup failure)"
              % (app["name"], proc.returncode), file=sys.stderr)
        return EXIT_ENVIRONMENT

    if not out.is_file() or not env_out.is_file():
        print("Error: cell %s did not write its result and environment reports" % app["name"],
              file=sys.stderr)
        return EXIT_ENVIRONMENT
    payload = read_json(out)
    if not isinstance(payload, dict) or not isinstance(payload.get("results"), list):
        print("Error: cell %s did not emit a canonical {results: [...]} payload" % app["name"],
              file=sys.stderr)
        return EXIT_FUNCTIONAL
    write_canonical(out, {"results": payload["results"]})

    env = read_json(env_out)
    expected_load = not args.negative_missing_lib
    if env.get("native_loaded") is not expected_load:
        print("Error: cell %s reported native_loaded=%r, expected %r"
              % (app["name"], env.get("native_loaded"), expected_load), file=sys.stderr)
        return EXIT_FUNCTIONAL
    # A negative run has no resolved SDK, so the version pin is not asserted there.
    if not args.negative_missing_lib:
        pinned = args.version or decl["version"]
        if env.get("sdk_version") != pinned:
            print("Error: cell %s resolved %r, lock pins %r"
                  % (app["name"], env.get("sdk_version"), pinned), file=sys.stderr)
            return EXIT_FUNCTIONAL

    print("  done [%s]: %d case(s), %d byte(s) canonical payload"
          % (app["name"], len(payload["results"]),
             len(canonical_bytes(payload["results"]))))
    return EXIT_OK if proc.returncode == EXIT_OK else EXIT_FUNCTIONAL


def main():
    p = argparse.ArgumentParser(description="KylinKeystore E2E internal run helper")
    p.add_argument("--build-only", action="store_true",
                   help="validate declaration, lock and selected cells; do not run apps")
    p.add_argument("--app", default="", help="select one cell by canonical name")
    p.add_argument("--platform", default="auto", help="select a whole platform cell")
    p.add_argument("--lang", default="all", help="select cells by language token")
    p.add_argument("--version", default="", help="pinned artifact version (must be in the lock)")
    p.add_argument("--strict", action="store_true", help="missing cell is a hard failure")
    p.add_argument("--negative-missing-lib", action="store_true",
                   help="C08 no-fallback mode: a hard native load error is the expected outcome")
    p.add_argument("--results-dir", default=str(default_results_dir()),
                   help="collected results (system temp folder by default)")
    args = p.parse_args()

    try:
        decl, lock = validate_declaration()
        if args.version:
            if not VERSION_RE.match(args.version):
                raise ValueError("illegal version shape %r" % args.version)
            if args.version not in lock["versions"]:
                raise ValueError("--version %s is not pinned in the committed lock"
                                 % args.version)
        apps = select_apps(args.app, args.platform, args.lang,
                            args.negative_missing_lib)
    except (ValueError, KeyError, OSError) as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return EXIT_ENVIRONMENT

    if args.build_only:
        return build_only(apps, lock, args.strict)

    try:
        resolver = preflight_published_bytes()
    except EnvironmentError as exc:
        print("Error: %s" % exc, file=sys.stderr)
        return EXIT_ENVIRONMENT
    print("  published-bytes resolver: %s" % resolver.name)

    outcome = EXIT_OK
    for app in apps:
        rc = run_app(app, args, decl)
        if rc == EXIT_ENVIRONMENT:
            return EXIT_ENVIRONMENT
        if rc == EXIT_FUNCTIONAL:
            outcome = EXIT_FUNCTIONAL
    return outcome


if __name__ == "__main__":
    sys.exit(main())
