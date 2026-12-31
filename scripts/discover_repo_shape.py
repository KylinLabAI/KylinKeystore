#!/usr/bin/env python3
"""Discover a repository's release shape without building anything.

The output is the sole input to the shape-coverage gate and to the Q0 step of
CI generation::

    {"surfaces": {...}, "shape": "client+sdk",
     "evidence": {"sdk_core": "include/acme.h:12"},
     "unknowns": [], "exemptions": []}

Detection is static and read-only. The examined scope is the repository root
plus the DIRECT CHILDREN of each scope root; recursion is deliberately avoided
so nested example/test projects cannot be mistaken for delivered bindings.
Binding detection is not reimplemented here: it reuses the sibling skill's
``audit_binding_coverage.py`` (resolved through ``KYLIN_RESOLVER_SKILL_DIR``).

See ``knowledges/full-stack-software-engineer/ReleaseAndDistribution/.unify_release_shape.md``
for the shape vocabulary and the obligation matrix.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

SERVER_MARKERS = ("Dockerfile", "docker-compose.yml", "docker-compose.yaml",
                  "server.py", "server.go", "server.js", "main_server.py")
CLIENT_MARKERS = ("package.json", "pyproject.toml", "Cargo.toml",
                  "tauri.conf.json", "electron-builder.yml", "pubspec.yaml",
                  "go.mod", "CMakeLists.txt")
CLIENT_ENTRY_FILES = ("main.go", "main.py", "index.ts", "main.ts", "main.dart")
C_ABI_HEADER_SUFFIXES = (".h", ".hpp")
VERSION_MACRO_RE = re.compile(
    r"^\s*#\s*define\s+\w*(VERSION|ABI)\w*\s+\S+", re.IGNORECASE | re.MULTILINE)
BUILD_MODE_RE = re.compile(r"-\s*buildmode\s*=\s*(c-shared|c-archive)")
CRATE_TYPE_RE = re.compile(r"^\s*crate-type\s*=\s*\[([^\]]*)\]", re.MULTILINE)
NOISY_DIRS = {"node_modules", ".git", "target", "build", "dist",
              "__pycache__", ".venv", "vendor"}

def _locate_binding_auditor() -> Path:
    """Resolve the sibling skill's binding auditor through the shared resolver.

    Cross-skill resolution is delegated; no inline ``../<skill>`` path is used.
    """
    env_dir = os.environ.get("KYLIN_RESOLVER_SKILL_DIR")
    if env_dir:
        candidate = Path(env_dir).resolve()
        scripts = (candidate / "scripts"
                   if (candidate / "scripts" / "kylin_locate.py").is_file()
                   else candidate)
    else:
        # kylin_locate documents a last-resort walk-up to find the RESOLVER's
        # own scripts dir. Use it so a clean checkout (and its unit tests) work
        # without env setup; the sibling skill itself is still resolved through
        # resolve_skill(), never by a hardcoded path.
        scripts = None
        for parent in Path(__file__).resolve().parents:
            probe = parent / "skills" / "resolve_reference" / "scripts"
            if (probe / "kylin_locate.py").is_file():
                scripts = probe
                break
        if scripts is None:
            raise RuntimeError(
                "KYLIN_RESOLVER_SKILL_DIR is not set and the resolver's own "
                "scripts dir could not be located; cannot resolve the binding "
                "auditor through resolve_reference")
        # resolve_ref.py (invoked by the resolver in a child process) reads the
        # env var itself, so export the dir we just located before calling it.
        os.environ["KYLIN_RESOLVER_SKILL_DIR"] = str(scripts.parent)
    if str(scripts) not in sys.path:
        sys.path.insert(0, str(scripts))
    from kylin_locate import resolve_skill  # type: ignore  # noqa: PLC0415
    skill = Path(resolve_skill("app-release-build-script-creator"))
    auditor = skill / "scripts" / "audit_binding_coverage.py"
    if not auditor.is_file():
        raise RuntimeError("binding auditor not found at %s" % auditor)
    return auditor


def _load_auditor(path: Path):
    spec = importlib.util.spec_from_file_location("_kylin_binding_audit", path)
    if spec is None or spec.loader is None:
        raise RuntimeError("cannot load binding auditor %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _is_binding_path(repo: Path, path) -> bool:
    """A binding marker must sit inside a scope dir, not at the repo root.

    The client application's own root manifest (``package.json``,
    ``pyproject.toml`` ...) is NOT a language binding. Excluding it is the
    guard against the false positive that would otherwise make every client
    repo look like ``client+sdk`` and force the shape gate to fail on a repo
    that has no SDK at all. Scope root NAMES are not hardcoded: the sibling
    auditor's BINDING_SCOPE is authoritative, so a repo using ``packages/``
    or any other custom root is detected correctly.
    """
    try:
        rel = Path(path).relative_to(repo) if Path(path).is_absolute() else Path(path)
    except ValueError:
        return False
    parts = rel.parts
    return (len(parts) >= 2 and parts[0] not in NOISY_DIRS
            and (repo / parts[0]).is_dir())


def _detected_bindings(repo: Path, evidence: dict, unknowns: list,
                       notes: list) -> list:
    """Reuse the sibling skill's detector; never duplicate its scan logic.

    `unknowns` means discovery could not conclude (hard failure); `notes`
    records expected, benign pruning that must NOT fail a valid repo.
    """
    auditor = _locate_binding_auditor()
    build_py = repo / "scripts" / "build.py"
    if build_py.is_file():
        # The generated build script carries BINDING_SCOPE, so the CLI is the
        # authoritative detected set. Do NOT re-filter its languages by a local
        # hardcoded root list: that silently drops custom-scope bindings and
        # turns this gate fail-OPEN. Only root-level client manifests are pruned.
        proc = subprocess.run(
            [sys.executable, str(auditor), str(build_py), "--json"],
            capture_output=True, text=True, check=False)
        # The sibling auditor exits 0 (clean) or 1 (findings) on a successful
        # run; findings are expected for an incomplete repo and its `detected`
        # set is still authoritative. Exit 2 means it could NOT parse the build
        # script. Never translate that into `bindings: []`: that would collapse
        # the shape to `client` and make the downstream gate green with zero
        # SDK obligations verified.
        if proc.returncode not in (0, 1):
            raise RuntimeError(
                "binding detection failed (exit %d): %s"
                % (proc.returncode, proc.stderr.strip() or "no output"))
        try:
            payload = json.loads(proc.stdout or "{}")
        except json.JSONDecodeError as exc:
            raise RuntimeError("binding detection returned invalid JSON: %s"
                               % exc)
        detected = payload.get("detected")
        if not isinstance(detected, dict):
            raise RuntimeError("binding detection returned no detected set "
                               "(%s)" % (proc.stderr.strip() or "empty output"))
        # The sibling auditor can exit 1 with an EMPTY `detected` set because it
        # could not read the scope declaration (e.g. missing `BINDING_SCOPE`):
        # it falls back to scanning only the repo root. That is a DEGRADED scan,
        # not a repo with no bindings. Accepting it collapses the shape to
        # `client` and makes the downstream gate green with zero SDK obligations.
        incomplete = {"missing-langs-declaration", "missing-scope-declaration",
                      "missing-scope-root", "missing-source-only-declaration"}
        # `missing-scope-root` is emitted as a WARNING (the sibling auditor
        # returns 0 with `detected: {}`), so BOTH channels must be inspected.
        reports = ((payload.get("findings") or [])
                   + (payload.get("warnings") or []))
        bad = [item.get("kind") for item in reports
               if isinstance(item, dict) and item.get("kind") in incomplete]
        if bad:
            raise RuntimeError(
                "binding detection could not establish its scan scope (%s); "
                "fix scripts/build.py declarations rather than treating the "
                "repo as client-only" % ", ".join(sorted(set(bad))))
        kept = []
        for lang, paths in sorted(detected.items()):
            usable = [path for path in (paths or [])
                      if _is_binding_path(repo, path)]
            if usable:
                kept.append(lang)
                evidence["binding:%s" % lang] = "%s:1" % (
                    Path(usable[0]).as_posix())
            else:
                notes.append(
                    "binding %r detected only at the repo root; treated as "
                    "the client manifest, not an SDK binding" % lang)
        return kept
    module = _load_auditor(auditor)
    warnings: list = []
    # Derive scope roots from the repo itself instead of a hardcoded tuple:
    # any non-noisy directory whose direct children hold binding markers.
    scope_roots = tuple(
        child.name for child in sorted(repo.iterdir())
        if child.is_dir() and child.name not in NOISY_DIRS)
    if not scope_roots:
        return []
    detected = module.detect(repo, scope_roots, warnings)
    kept = {}
    for lang, paths in sorted(detected.items()):
        usable = [path for path in paths if _is_binding_path(repo, path)]
        if usable:
            kept[lang] = usable
            evidence["binding:%s" % lang] = "%s:1" % module._rel(usable[0], repo)
    for warning in warnings:
        notes.append("binding scan: %s" % warning.get("detail", warning))
    return sorted(kept)


def _line_of(path: Path, predicate) -> int:
    try:
        for number, line in enumerate(path.read_text(
                encoding="utf-8", errors="replace").splitlines(), 1):
            if predicate(line):
                return number
    except OSError:
        pass
    return 1


def _evidence(path: Path, repo: Path, line: int) -> str:
    try:
        rel = path.relative_to(repo).as_posix()
    except ValueError:
        rel = path.as_posix()
    return "%s:%d" % (rel, line)


def _nested_core_header(repo: Path):
    """(header, core_dir) for a nested `core/include/<product>.h` layout, or (None, None)."""
    core = repo / "core"
    if not core.is_dir():
        return None, None
    include = core / "include"
    if not include.is_dir():
        return None, None
    for candidate in sorted(include.iterdir()):
        if (candidate.is_file()
                and candidate.suffix in C_ABI_HEADER_SUFFIXES
                and VERSION_MACRO_RE.search(candidate.read_text(
                    encoding="utf-8", errors="replace"))):
            return candidate, core
    return None, None


def _rust_core_producer(repo: Path, nested_core):
    """(Cargo.toml, line) when a Rust crate declares a cdylib/staticlib producer."""
    if nested_core is not None:
        candidates = [nested_core / "Cargo.toml"]
    else:
        candidates = [child / "Cargo.toml" for child in sorted(repo.iterdir())
                      if child.is_dir() and child.name not in NOISY_DIRS]
        candidates.append(repo / "Cargo.toml")
    seen = set()
    for cargo in candidates:
        if cargo in seen or not cargo.is_file():
            continue
        seen.add(cargo)
        text = cargo.read_text(encoding="utf-8", errors="replace")
        for number, line in enumerate(text.splitlines(), 1):
            match = CRATE_TYPE_RE.search(line)
            if match and any(token in match.group(1)
                              for token in ("cdylib", "staticlib")):
                return cargo, number
    return None, 0


def _sdk_core(repo: Path, evidence: dict, unknowns: list) -> bool:
    """A public C ABI core needs header + version macro, a c-shared/c-archive
    producer (or a Rust cdylib/staticlib crate), and an include/lib install
    prefix. One of the three alone is not enough (guards against mistaking a
    sample header for a delivered core). A nested `<core>/include/<product>.h`
    layout (Rust core under `core/`) is recognised as the install prefix when
    its crate declares cdylib/staticlib."""
    header = None
    nested_core = None
    for name in ("include", "sdk", "."):
        base = repo if name == "." else repo / name
        if not base.is_dir():
            continue
        for candidate in sorted(base.iterdir()):
            if (candidate.is_file()
                    and candidate.suffix in C_ABI_HEADER_SUFFIXES
                    and VERSION_MACRO_RE.search(candidate.read_text(
                        encoding="utf-8", errors="replace"))):
                header = candidate
                break
        if header is not None:
            break
    if header is None:
        header, nested_core = _nested_core_header(repo)
    if header is None:
        return False
    producer = None
    producer_line = 0
    for candidate in sorted(repo.iterdir()):
        if candidate.is_dir() and candidate.name not in NOISY_DIRS:
            for child in sorted(candidate.iterdir()):
                if child.is_file() and child.suffix in (".go", ".py", ".sh", ".md"):
                    if BUILD_MODE_RE.search(child.read_text(
                            encoding="utf-8", errors="replace")):
                        producer = child
                        producer_line = _line_of(
                            producer, lambda ln: bool(BUILD_MODE_RE.search(ln)))
                        break
        if producer is not None:
            break
        if candidate.is_file() and BUILD_MODE_RE.search(candidate.read_text(
                encoding="utf-8", errors="replace")):
            producer = candidate
            producer_line = _line_of(
                producer, lambda ln: bool(BUILD_MODE_RE.search(ln)))
            break
    if producer is None:
        producer, producer_line = _rust_core_producer(repo, nested_core)
    if producer is None:
        unknowns.append("sdk_core: a versioned public C ABI header exists but "
                        "no -buildmode=c-shared|c-archive or Rust cdylib/staticlib "
                        "producer was found")
        return False
    if nested_core is not None:
        install_prefix = (nested_core / "include").is_dir()
    else:
        install_prefix = (repo / "include").is_dir() or (repo / "lib").is_dir()
    if not install_prefix:
        unknowns.append("sdk_core: no include/ + lib/ installation prefix")
        return False
    evidence["sdk_core"] = _evidence(
        header, repo, _line_of(header, lambda ln: bool(VERSION_MACRO_RE.search(ln))))
    evidence["sdk_core:producer"] = _evidence(producer, repo, producer_line)
    return True


def _surface_dirs(repo: Path):
    """Root first, then direct non-noisy child directories (monorepo layout)."""
    yield repo
    for child in sorted(repo.iterdir()):
        if child.is_dir() and child.name not in NOISY_DIRS:
            yield child


def _server(repo: Path, evidence: dict) -> bool:
    for base in _surface_dirs(repo):
        for name in SERVER_MARKERS:
            candidate = base / name
            if candidate.is_file():
                evidence["server"] = _evidence(candidate, repo, 1)
                return True
    return False


def _client_app_marker(base: Path) -> bool:
    """A client-app manifest/entry marker that overrides a server marker."""
    for name in ("pubspec.yaml", "tauri.conf.json", "electron-builder.yml",
                 "main.dart", "main.ts", "index.ts"):
        if (base / name).is_file():
            return True
    return False


def _client(repo: Path, evidence: dict) -> bool:
    for base in _surface_dirs(repo):
        if base != repo and any((base / marker).is_file()
                                for marker in SERVER_MARKERS) \
                and not _client_app_marker(base):
            # A child carrying an explicit server marker (e.g. backend/Dockerfile)
            # is a server surface, not a client even if it has a pyproject.toml.
            # A dockerized frontend (app/pubspec.yaml + app/Dockerfile) still
            # counts as client because its app manifest is present.
            continue
        for name in (*CLIENT_MARKERS, *CLIENT_ENTRY_FILES):
            candidate = base / name
            if candidate.is_file():
                evidence["client"] = _evidence(candidate, repo, 1)
                return True
    return False


def _mobile_tokens(dep: dict) -> set:
    """Every slot/platform token a locked dependency declares (incl. ci_slices)."""
    tokens = set()
    platforms = dep.get("platforms")
    if isinstance(platforms, dict):
        for key, value in platforms.items():
            tokens.add(str(key))
            if isinstance(value, dict):
                slots = value.get("slots")
                if isinstance(slots, list):
                    tokens.update(str(item) for item in slots)
                elif isinstance(slots, dict):
                    tokens.update(str(item) for item in slots)
                if isinstance(value.get("platform"), str):
                    tokens.add(value["platform"])
    ci_slices = dep.get("ci_slices")
    if isinstance(ci_slices, list):
        for item in ci_slices:
            if isinstance(item, dict) and isinstance(item.get("platform"), str):
                tokens.add(item["platform"])
    return tokens


def _dir_evidence(path: Path, repo: Path) -> str:
    for name in ("Info.plist", "project.pbxproj", "Podfile"):
        candidate = path / name
        if candidate.is_file():
            return _evidence(candidate, repo, 1)
    for child in sorted(path.rglob("*")):
        if child.is_file() and child.suffix in (
                ".plist", ".pbxproj", ".xcconfig", ".gradle", ".kts", ".xml"):
            return _evidence(child, repo, 1)
    return _evidence(path, repo, 1)


def _mobile_target_families(repo: Path, evidence: dict) -> set:
    """Mobile target families declared by the repo itself (ios / android).

    A native SDK dependency locked for a mobile app requires every target
    architecture the app actually builds, even when the lock's host-platform
    proof does not yet enumerate the per-architecture mobile slots.
    """
    families = set()
    for root, dirs, files in os.walk(repo):
        root_path = Path(root)
        child_dirs = list(dirs)
        try:
            depth = len(root_path.relative_to(repo).parts)
        except ValueError:
            depth = 0
        if depth >= 2:
            dirs[:] = []
        else:
            dirs[:] = [d for d in dirs if d not in NOISY_DIRS]
        if any(name.endswith(".xcodeproj") for name in child_dirs) \
                or "project.pbxproj" in files:
            if "ios" not in families:
                evidence.setdefault("mobile_target:ios",
                                    _dir_evidence(root_path, repo))
            families.add("ios")
        if root_path.name == "ios" and (files or child_dirs):
            evidence.setdefault("mobile_target:ios",
                                _dir_evidence(root_path, repo))
            families.add("ios")
        if root_path.name == "android" and (
                any(name.startswith("build.gradle") for name in files)
                or "AndroidManifest.xml" in files
                or (root_path / "app").is_dir()):
            candidate = root_path / "app" / "build.gradle.kts"
            if not candidate.is_file():
                candidate = root_path / "app" / "build.gradle"
            if not candidate.is_file():
                candidate = root_path / "AndroidManifest.xml"
            if not candidate.is_file():
                candidate = root_path
            evidence.setdefault("mobile_target:android",
                                _evidence(candidate, repo, 1))
            families.add("android")
    return families


def _native_sdk_slices(repo: Path, evidence: dict) -> list:
    """App-shaped native SDK simulator/emulator verification slices.

    Reads the root ``kylinartifacts.lock`` (authoritative dependency closure)
    and derives the complete CI verification slice set for every mobile target
    architecture. An iOS native SDK dependency requires BOTH simulator slices
    (``ios-sim-arm64`` and ``ios-sim-x64``); an Android native SDK dependency
    requires the x86_64 emulator slice (``android-x64``). A locked dependency
    consumed by a mobile app that declares iOS / Android targets requires that
    family's slices even when the lock proof lists only host/platform-neutral
    slots. A malformed lock is a hard failure rather than a silent empty set.
    """
    lock = repo / "kylinartifacts.lock"
    if not lock.is_file():
        return []
    try:
        data = json.loads(lock.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RuntimeError("cannot parse kylinartifacts.lock: %s" % exc)
    deps = data.get("dependencies") if isinstance(data, dict) else None
    if not isinstance(deps, list):
        return []
    slices = set()
    families = None
    for dep in deps:
        if not isinstance(dep, dict) or not dep.get("link"):
            continue
        if families is None:
            families = _mobile_target_families(repo, evidence)
        tokens = _mobile_tokens(dep)
        if any(token.startswith("ios-") or token == "ios"
               for token in tokens) or "ios" in families:
            slices.update(("ios-sim-arm64", "ios-sim-x64"))
        if any(token.startswith("android-") for token in tokens) \
                or "android" in families:
            slices.add("android-x64")
    if slices:
        evidence["native_sdk_slices"] = sorted(slices)
        for slug in sorted(slices):
            evidence["native_sdk_slice:%s" % slug] = "kylinartifacts.lock:1"
    return sorted(slices)


def discover(repo: Path) -> dict:
    """Return the discovery record for ``repo`` (static, read-only)."""
    if not repo.is_dir():
        raise RuntimeError("not a directory: %s" % repo)
    evidence: dict = {}
    unknowns: list = []
    notes: list = []
    surfaces = {
        "client": _client(repo, evidence),
        "sdk_core": _sdk_core(repo, evidence, unknowns),
        "bindings": [],
        "server": _server(repo, evidence),
    }
    surfaces["bindings"] = _detected_bindings(repo, evidence, unknowns, notes)
    has_sdk = surfaces["sdk_core"] or bool(surfaces["bindings"])
    parts = []
    if surfaces["client"]:
        parts.append("client")
    if has_sdk:
        parts.append("sdk")
    if surfaces["server"]:
        parts.append("backend" if surfaces["client"] else "service")
    if not parts:
        shape = "unknown"
        unknowns.append("no recognized surface at the repository root; "
                        "shape must not default to client")
    elif has_sdk and not surfaces["client"] and not surfaces["server"]:
        shape = "sdk"
    else:
        shape = "+".join(parts)
    native_sdk_slices = (_native_sdk_slices(repo, evidence)
                         if surfaces["client"] and not surfaces["sdk_core"] else [])
    return {
        "surfaces": surfaces,
        "shape": shape,
        "native_sdk_slices": native_sdk_slices,
        "evidence": evidence,
        "unknowns": unknowns,
        "notes": notes,
        "exemptions": [],
    }


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", default=".", help="repository root")
    parser.add_argument("--json", action="store_true", dest="as_json",
                        help="emit the discovery record as JSON")
    parser.add_argument("--out", default=None,
                        help="also write the record to this path "
                             "(e.g. ci/repo-shape.json)")
    args = parser.parse_args(argv)
    try:
        record = discover(Path(args.repo).resolve())
    except (RuntimeError, OSError) as exc:
        print("cannot discover repo shape: %s" % exc, file=sys.stderr)
        return 2
    text = json.dumps(record, indent=2, sort_keys=True)
    if record["shape"] == "unknown" or record.get("unknowns"):
        # Never persist a record that could be committed and later read by a Q0
        # that ignores this process's exit code. An unresolved shape / any
        # unresolved unknown is a hard, named failure (exit 2), not a file.
        print("shape discovery failed: %s"
              % ("; ".join(record["unknowns"]) or "shape is unknown"),
              file=sys.stderr)
        return 2
    if args.out:
        out = Path(args.out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text + "\n", encoding="utf-8")
    print(text if args.as_json or not args.out else text)
    return 0


if __name__ == "__main__":
    sys.exit(main())
