#!/usr/bin/env python3
"""Reproducible inventory evidence for the KylinKeystore release surface.

Phase 0 of the SDK wrapper & E2E plan ("Baseline lock") requires the inventory
in `§1` to be reproducible from a fresh checkout, and `§0` lists five shell
commands that do it. Those commands are macOS/Linux bash (`find`, `ls -l`,
`tar -tzf`, `grep`); this script is the host-independent form so the same
evidence can be produced on Windows, Linux and macOS without a shell dialect.

It is **read-only**: it never builds, packages, or writes a file. Running it on
a checkout that has not been built reports the release slots as MISSING, which
is the honest answer — a fresh clone carries no `build/dist/`.

Exit codes:
  0  the inventory was printed (and, with --strict, every declared release
     slot has exactly one asset)
  1  --strict was requested and a declared slot is missing, or more than one
     asset claims the same slot
"""

from __future__ import annotations

import argparse
import fnmatch
import importlib.util
import re
import sys
import tarfile
from pathlib import Path

# The wrapper tree root has a fixed name; language folders are its children.
WRAPPER_ROOT = "wrappers"
# The declarations §1 cites from scripts/build.py.
DECLARATIONS = ("LANGS", "PRODUCIBLE_PLATFORMS", "EXPECTED_RELEASE_SLOTS",
                "CONFORMANCE_LANGS")


def load_build_module(repo_root: Path):
    """Import scripts/build.py as a module (its top level only defines constants).

    Bytecode writing is disabled first: this script promises not to write into
    the repository tree, and importing a module would otherwise drop
    `scripts/__pycache__/build.*.pyc` there.
    """
    sys.dont_write_bytecode = True
    path = repo_root / "scripts" / "build.py"
    spec = importlib.util.spec_from_file_location("kylinkeystore_build", path)
    if spec is None or spec.loader is None:  # pragma: no cover - defensive
        raise SystemExit("cannot load %s" % path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def ignored(name: str, patterns) -> bool:
    """Whether a wrapper entry is packaging-excluded (same list as build.py)."""
    return any(fnmatch.fnmatch(name, pattern) for pattern in patterns)


def wrapper_tree(repo_root: Path, patterns) -> list[str]:
    """Wrapper entries to a depth of two, minus the packaging ignore list (plan §0)."""
    root = repo_root / WRAPPER_ROOT
    if not root.is_dir():
        return []
    entries: list[str] = []
    for child in sorted(root.iterdir()):
        if ignored(child.name, patterns):
            continue
        entries.append(child.relative_to(repo_root).as_posix())
        if not child.is_dir():
            continue
        for grandchild in sorted(child.iterdir()):
            if ignored(grandchild.name, patterns):
                continue
            entries.append(grandchild.relative_to(repo_root).as_posix())
    return entries


def dist_assets(repo_root: Path) -> dict[str, dict]:
    """Every delivery asset in build/dist with its size and sidecar state."""
    dist = repo_root / "build" / "dist"
    if not dist.is_dir():
        return {}
    assets: dict[str, dict] = {}
    for item in sorted(dist.iterdir()):
        if not item.is_file():
            continue
        if item.name.endswith(".sha256"):
            continue
        assets[item.name] = {
            "size": item.stat().st_size,
            "sidecar": (dist / (item.name + ".sha256")).is_file(),
        }
    return assets


def archive_members(path: Path) -> list[str]:
    """Members of one tarball; empty when it is not a readable archive."""
    try:
        with tarfile.open(str(path), "r:*") as tf:
            return [m.name for m in tf.getmembers() if m.isfile()]
    except (OSError, tarfile.TarError) as exc:  # a corrupt asset is evidence too
        return ["<unreadable: %s>" % exc]


def slot_of(filename: str, product: str, version: str) -> str | None:
    """Map `<product>-<version>-<slot>.<ext>` onto its declared slot name.

    The slot is everything after the version prefix, minus the extension. Core
    slices are `<os>-<arch>`; wrappers are `<language>-any`.
    """
    match = re.match(r"^" + re.escape(product) + r"-" + re.escape(version) + r"-(.*)$", filename)
    if not match:
        return None
    rest = match.group(1)
    for ext in (".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst"):
        if rest.endswith(ext):
            return rest[: -len(ext)]
    return Path(rest).stem


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo-root", default=None,
                        help="repository root (default: this script's parent's parent)")
    parser.add_argument("--strict", action="store_true",
                        help="exit 1 when a declared release slot has no asset in build/dist")
    args = parser.parse_args()

    repo_root = (Path(args.repo_root).resolve() if args.repo_root
                 else Path(__file__).resolve().parents[1])
    print("repo: %s" % repo_root)
    build = load_build_module(repo_root)
    product, version = build.PRODUCT, build.resolve_version(None)

    print("\n## wrappers (depth <= 2, packaging ignore list applied)")
    tree = wrapper_tree(repo_root, getattr(build, "WRAPPER_IGNORE", ()))
    for entry in tree:
        print("  " + entry)
    languages = build.LANGS
    print("  language folders: " + ", ".join(
        "%s=%s" % (lang, "present" if (repo_root / WRAPPER_ROOT / lang).is_dir() else "MISSING")
        for lang in languages))

    print("\n## build/dist")
    assets = dist_assets(repo_root)
    if not assets:
        print("  (absent — a fresh checkout has no build/dist/ until `build` + `package` run)")
    for name, info in assets.items():
        print("  %s  %d bytes  sha256=%s" % (name, info["size"],
                                            "yes" if info["sidecar"] else "MISSING"))

    print("\n## archive contents")
    if assets:
        dist = repo_root / "build" / "dist"
        for name in assets:
            if not name.endswith((".tar.gz", ".tar.bz2", ".tar.xz", ".tar.zst")):
                continue
            print("  %s" % name)
            for member in archive_members(dist / name):
                print("    " + member)

    print("\n## scripts/build.py declarations")
    for name in DECLARATIONS:
        value = getattr(build, name, None)
        if value is not None:
            print("  %s = %s" % (name, value))

    print("\n## release slots (%s-%s)" % (product, version))
    declared = list(build.EXPECTED_RELEASE_SLOTS)
    present: dict[str, list[str]] = {}
    for name in assets:
        slot = slot_of(name, product, version)
        if slot is not None:
            present.setdefault(slot, []).append(name)
    missing = [slot for slot in declared if slot not in present]
    duplicates = [slot for slot, names in present.items() if len(names) > 1]
    for slot in declared:
        names = present.get(slot, [])
        if len(names) == 1:
            print("  present  %-18s %s" % (slot, names[0]))
        elif names:
            print("  DUPLICATE %-17s %s" % (slot, ", ".join(names)))
        else:
            print("  MISSING  %-18s" % slot)
    archived = sorted(slot for slot in present if slot not in declared)
    for slot in archived:
        print("  extra    %-18s %s" % (slot, ", ".join(present[slot])))
    print("  %d/%d declared slots present" % (len(declared) - len(missing), len(declared)))

    failed = []
    if missing:
        failed.append("missing declared slot(s): " + ", ".join(missing))
    if duplicates:
        failed.append("slot claimed by more than one asset: " + ", ".join(duplicates))
    if args.strict and failed:
        print("\nFAIL: " + "; ".join(failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
