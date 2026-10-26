#!/usr/bin/env python3
"""Cross-language conformance orchestrator for KylinKeystore wrappers.

Loads ``test/fixtures/cases.json`` and drives every requested language wrapper
through the same stateful steps (delete / exists / set / get / backend). A case
passes only when every step's response matches the fixture exactly.

Each language runner is a long-lived JSON-lines RPC process:

    request:  {"op": "set", "name": "...", "value": "..."}
    response: {"ok": true}
              {"ok": false, "error": "not_found", "message": "..."}
              {"ok": true, "value": "..."}
              {"ok": true, "exists": true}
              {"ok": true, "backend": "os-keystore"}

Secret values travel only over that pipe. On a mismatch this script prints the
byte length and a SHA-256 prefix — never the value itself.

Usage:
    python test/runners/conformance.py --lang rust --lang go
    python test/runners/conformance.py --lang rust --no-build

Exit code 0 means every requested language matched every case.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path
from string import Template

REPO_ROOT = Path(__file__).resolve().parents[2]
FIXTURES = REPO_ROOT / "test" / "fixtures" / "cases.json"


def fingerprint(value: str) -> str:
    """Describe a value without printing it."""
    data = value.encode("utf-8")
    return f"len={len(data)} sha256={hashlib.sha256(data).hexdigest()[:12]}"


def expand(value, variables: dict[str, str]):
    """Expand a fixture template or a ``{"repeat": {...}}`` generator."""
    if isinstance(value, dict) and "repeat" in value:
        spec = value["repeat"]
        return str(spec["text"]) * int(spec["count"])
    if not isinstance(value, str):
        return value
    return Template(value).safe_substitute(variables)


class RpcRunner:
    """One long-lived language runner process."""

    def __init__(self, lang: str, cmd: list[str], cwd: Path, env: dict[str, str]):
        self.lang = lang
        self.cmd = cmd
        self.cwd = cwd
        self.env = env
        self.proc: subprocess.Popen[str] | None = None

    def start(self) -> None:
        self.proc = subprocess.Popen(
            self.cmd,
            cwd=str(self.cwd),
            env=self.env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            bufsize=1,
        )

    def request(self, payload: dict) -> dict:
        if self.proc is None or self.proc.stdin is None or self.proc.stdout is None:
            raise RuntimeError("runner is not running")
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()
        line = self.proc.stdout.readline()
        if not line:
            detail = ""
            if self.proc.poll() is not None and self.proc.stderr is not None:
                detail = self.proc.stderr.read().strip()
            raise RuntimeError(f"runner exited before replying: {detail}")
        return json.loads(line)

    def stop(self) -> None:
        if self.proc is None:
            return
        try:
            if self.proc.stdin is not None:
                self.proc.stdin.close()
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.kill()
        if self.proc.returncode not in (0, None) and self.proc.stderr is not None:
            detail = self.proc.stderr.read().strip()
            if detail:
                print(f"[{self.lang}] runner stderr:\n{detail}", file=sys.stderr)


def rust_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "rust",
        ["cargo", "run", "--quiet", "-p", "kylinkeystore-conformance-runner"],
        REPO_ROOT,
        env,
    )


def go_runner(env: dict[str, str]) -> RpcRunner:
    return RpcRunner(
        "go",
        ["go", "run", "./cmd/conformance-runner"],
        REPO_ROOT / "wrappers" / "go",
        env,
    )


RUNNERS = {"rust": rust_runner, "go": go_runner}


def build_core(env: dict[str, str]) -> None:
    proc = subprocess.run(
        ["cargo", "build", "--quiet", "-p", "kylinkeystore"],
        cwd=str(REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    if proc.returncode != 0:
        raise SystemExit("cargo build -p kylinkeystore failed:\n" + proc.stderr)


def core_library() -> Path:
    explicit = os.environ.get("KYLINKEYSTORE_LIB")
    if explicit:
        path = Path(explicit)
        if not path.is_file():
            raise SystemExit(f"KYLINKEYSTORE_LIB does not exist: {path}")
        return path

    name = {
        "win32": "kylinkeystore.dll",
        "darwin": "libkylinkeystore.dylib",
    }.get(sys.platform, "libkylinkeystore.so")
    for profile in ("release", "debug"):
        for sub in ("", "deps"):
            path = REPO_ROOT / "target" / profile / sub / name
            if path.is_file():
                return path
    raise SystemExit("core library not found; run cargo build -p kylinkeystore")


def expand_expect(expect: dict, variables: dict[str, str]) -> dict:
    """Expand `$` templates inside a step's expectation."""
    expanded: dict = {}
    for key, value in expect.items():
        if key == "value" and isinstance(value, str):
            expanded[key] = expand(value, variables)
        else:
            expanded[key] = value
    return expanded


def check(expect: dict, response: dict) -> str | None:
    """Return a redacted problem description, or None when the step matched."""
    if not response.get("ok", False):
        got = response.get("error", "unknown")
        if "error" in expect:
            if got != expect["error"]:
                return f"expected error {expect['error']!r}, got {got!r}"
            return None
        return f"expected success, got error {got!r}"

    if "error" in expect:
        return f"expected error {expect['error']!r}, got success"

    if "value" in expect:
        if "value" not in response:
            return "expected a value, got none"
        expected = expect["value"]
        got = response["value"]
        if got != expected:
            return f"value mismatch (expected {fingerprint(expected)}, got {fingerprint(got)})"
        return None

    if "exists" in expect:
        if response.get("exists") != expect["exists"]:
            return f"expected exists={expect['exists']!r}, got {response.get('exists')!r}"
        return None

    if "backend" in expect:
        if response.get("backend") != expect["backend"]:
            return f"expected backend={expect['backend']!r}, got {response.get('backend')!r}"
        return None

    return None


def run_case(runner: RpcRunner, case: dict, namespace: str, run_id: str):
    """Run one case; return (names used, list of step problems)."""
    variables = {"ns": namespace, "run": run_id, "case": case["name"]}
    for key, value in case.get("vars", {}).items():
        variables[key] = expand(value, variables)

    names: list[str] = []
    problems: list[str] = []

    for index, step in enumerate(case["steps"], start=1):
        name = expand(step.get("name", ""), variables)
        names.append(name)
        payload = {"op": step["op"], "name": name}
        if "value" in step:
            payload["value"] = expand(step["value"], variables)

        expect = expand_expect(step.get("expect", {"ok": True}), variables)
        try:
            response = runner.request(payload)
        except Exception as exc:  # noqa: BLE001 - surfaced as a step failure
            problems.append(f"step {index} ({step['op']}): runner error: {exc}")
            break

        problem = check(expect, response)
        if problem:
            problems.append(f"step {index} ({step['op']}): {problem}")

    return names, problems


def cleanup(runner: RpcRunner, names: list[str]) -> None:
    """Best-effort delete of every name the case touched."""
    for name in names:
        try:
            runner.request({"op": "delete", "name": name})
        except Exception:  # noqa: BLE001 - cleanup must never mask the result
            return


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", action="append", choices=sorted(RUNNERS), required=True)
    parser.add_argument(
        "--no-build",
        action="store_true",
        help="skip `cargo build -p kylinkeystore` (the library must already exist)",
    )
    args = parser.parse_args()

    fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
    cases = fixture["cases"]
    if not cases:
        raise SystemExit("no conformance cases")

    env = os.environ.copy()
    if not args.no_build:
        build_core(env)
    library = core_library()
    env["KYLINKEYSTORE_LIB"] = str(library)
    print(f"core library: {library}")

    run_id = f"{os.getpid()}-{time.time_ns()}"
    total_steps = sum(len(case["steps"]) for case in cases)
    passed = 0
    failed = 0

    for lang in args.lang:
        runner = RUNNERS[lang](env)
        try:
            runner.start()
        except Exception as exc:  # noqa: BLE001 - reported as a language failure
            print(f"[{lang}] FAIL: cannot start runner: {exc}")
            failed += total_steps
            continue

        all_names: list[str] = []
        try:
            for case in cases:
                names, problems = run_case(runner, case, fixture["namespace"], run_id)
                all_names.extend(names)
                if problems:
                    failed += len(problems)
                    for problem in problems:
                        print(f"[{lang}] FAIL {case['name']} {problem}")
                else:
                    passed += len(case["steps"])
                    print(f"[{lang}] PASS {case['name']}")
        finally:
            cleanup(runner, all_names)
            runner.stop()

    print(f"\nconformance: {passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
