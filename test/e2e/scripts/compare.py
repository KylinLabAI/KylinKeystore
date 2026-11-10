#!/usr/bin/env python3
"""Internal E2E helper: byte-identical cross-language conformance comparison.

Called only by ``scripts/build.py test --e2e`` after ``run.py``. It compares
just the canonical ``results`` array of each app against the reviewed golden,
so a run fails even when every app individually returned exit code 0.
"""

import argparse
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = Path(__file__).resolve().parents[2] / "tools"
sys.path.insert(0, str(TOOLS))
from canonical_json import canonical_bytes, read_json, write_canonical  # noqa: E402


def default_results_dir():
    return Path(os.environ.get("KYLINKEYSTORE_E2E_RESULTS")
                or (Path(tempfile.gettempdir()) / "kylinkeystore" / "e2e-results"))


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
        # Must mirror run.py's negative selection, otherwise the C08 mode
        # would demand result files from cells that cannot run it.
        apps = [a for a in apps if a.get("negative_missing_lib")]
    if not apps:
        raise ValueError("no E2E cell matched the comparison selection")
    return apps


def compare(golden_path, results_dir, apps, strict):
    golden_payload = read_json(golden_path)
    golden = canonical_bytes(golden_payload["results"])
    compared = []
    mismatches = []
    skipped = []

    for app in apps:
        path = results_dir / (app["name"] + ".json")
        if not path.is_file():
            if strict:
                mismatches.append({"app": app["name"], "reason": "missing result payload"})
            else:
                skipped.append(app["name"])
            continue
        payload = read_json(path)
        actual = canonical_bytes(payload["results"])
        ok = actual == golden
        compared.append({"app": app["name"], "bytes": len(actual), "identical": ok})
        if not ok:
            mismatches.append({"app": app["name"], "reason": "canonical results differ",
                               "expected_bytes": len(golden), "actual_bytes": len(actual)})
        print("  %s %-26s %d byte(s) %s"
              % ("PASS" if ok else "FAIL", app["name"], len(actual),
                 "identical" if ok else "MISMATCH"))

    report = {"golden": str(golden_path.relative_to(ROOT)),
              "golden_bytes": len(golden),
              "compared": compared,
              "skipped": skipped,
              "mismatches": mismatches,
              "strict": strict}
    write_canonical(results_dir / "comparison.json", report)
    print("  comparison report: %s" % (results_dir / "comparison.json"))
    return 1 if mismatches else 0


def main():
    p = argparse.ArgumentParser(description="KylinKeystore E2E internal compare helper")
    p.add_argument("--golden", default=str(ROOT / "golden" / "v1.json"))
    p.add_argument("--results-dir", default=str(default_results_dir()))
    p.add_argument("--app", default="")
    p.add_argument("--platform", default="auto")
    p.add_argument("--lang", default="all")
    p.add_argument("--strict", action="store_true",
                   help="a missing cell is a conformance failure, never a silent green")
    p.add_argument("--negative-missing-lib", action="store_true",
                   help="compare only the C08 negative-mode cells")
    args = p.parse_args()

    try:
        apps = select_apps(args.app, args.platform, args.lang,
                           args.negative_missing_lib)
        return compare(Path(args.golden).resolve(), Path(args.results_dir).resolve(),
                       apps, args.strict)
    except (ValueError, KeyError, OSError) as exc:
        write_canonical(Path(args.results_dir).resolve() / "comparison.json",
                        {"error": str(exc), "mismatches": [{"reason": str(exc)}]})
        print("Error: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
