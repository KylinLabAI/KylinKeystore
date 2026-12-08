#!/usr/bin/env python3
"""Cross-language end-to-end harness for KylinKeystore (plan §4 / §6 Phase 3).

This is the sibling orchestrator of ``conformance.py``: it reuses the same
language-runner factories and the same shared fixture, then adds the cases that
need more than one process or more than one language:

    E2E-01  packaged core slice loads; an explicit missing-library path fails closed
    E2E-02  backend identity
    E2E-03..E2E-10  the shared fixture, one run per registered language
    E2E-11  embedded-NUL rejection (shared fixture)
    E2E-12  invalid UTF-8 is rejected at the wrapper boundary (Python probe)
    E2E-13  pairwise interop matrix (write in A, read in B)
    E2E-14  redaction: str/repr/format never render a value (Python probe)
    E2E-15  error text never contains the value
    E2E-16  thread-local last_error isolation (direct C ABI probe)
    E2E-17  fail-closed on a Linux session with no Secret Service and no pass
    E2E-18  two concurrent processes do not interfere
    E2E-19  ABI symbol parity + the header contract test
    E2E-20  packaged artifact integrity (sidecar + in-package metadata)
    E2E-21  Go CGO_ENABLED=0 fails closed (R5: no pure-Go fallback)
    E2E-22  Windows Credential Manager size boundary
    E2E-23  mobile smoke: the iOS / Android samples' built-in self-test

Usage::

    python test/runners/e2e.py --lang python,node,cpp --strict --real-os
    python test/runners/e2e.py --lang python --mode packaged --no-build --real-os
    python test/runners/e2e.py --lang python --case E2E-19 --real-os

Real-OS validation is opt-in. Without ``--real-os`` (or
``KYLINKEYSTORE_RUN_REAL_OS=1``) the harness neither resolves nor loads the
core, starts no language runner and never touches the OS keystore, so a local
run cannot pop a system authorization dialog; every case that needs the store
is recorded as a documented skip. Only E2E-20 (artifact integrity) and E2E-21
(Go no-CGO fail-closed) run unconditionally. CI passes ``--real-os``.

The harness never prints a secret value: it prints sizes, case ids, language
names and redacted failure descriptions only.
"""

from __future__ import annotations

import argparse
import ctypes
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO_ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))

import conformance as conf  # noqa: E402  (path-dependent import)
from module_contract import clean_environment  # noqa: E402

FIXTURES = REPO_ROOT / "test" / "fixtures" / "cases.json"
DIST = REPO_ROOT / "build" / "dist"
PYTHON_WRAPPER = REPO_ROOT / "wrappers" / "python"
PRODUCT = "kylinkeystore"

CASE_ORDER = ["E2E-%02d" % number for number in range(1, 24)]

# E2E-23 (plan §4.2): each mobile sample ships `run.sh` that boots the
# simulator/emulator, installs the app and prints the in-app self-test result.
MOBILE_SAMPLES = {
    "ios": ("sampleIOSSwiftTest", "sampleIOSDartTest"),
    "android": ("sampleAndroidKotlinTest", "sampleAndroidDartTest"),
}
MOBILE_CASES = 7

# The fixture case -> E2E id mapping (plan §4.1). E2E-07 has its own exists
# probe: the fixture's exists steps live in two different cases.
FIXTURE_IDS = {
    "backend_name": "E2E-02",
    "round_trip": "E2E-03",
    "overwrite": "E2E-04",
    "missing_get": "E2E-05",
    "delete_missing_is_ok": "E2E-06",
    "empty_value": "E2E-08",
    "unicode_value": "E2E-09",
    "long_value": "E2E-10",
    "embedded_nul_rejected": "E2E-11",
}

# Native C ABI exports (core/src/ffi.rs). The wasm alloc/free helpers are
# cfg(target_arch = "wasm32"), so they are absent from every native slice.
EXPECTED_C_SYMBOLS = {
    "kylinkeystore_set",
    "kylinkeystore_get",
    "kylinkeystore_delete",
    "kylinkeystore_exists",
    "kylinkeystore_backend_name",
    "kylinkeystore_last_error",
}

# Slots a published asset may use (scripts/build.py EXPECTED_RELEASE_SLOTS).
SLOTS = (
    "darwin-x64", "darwin-arm64", "linux-x64", "windows-x64",
    "ios-arm64", "android-arm64", "ohos-arm64",
    "cplusplus-any", "python-any", "go-any", "swift-any", "dart-any",
    "js-any", "jslite-any", "java-any", "kotlin-any", "arkts-ohos-arm64",
)

SENTINEL = "E2E-SENTINEL-5f3c1a9d"

# Opt-in switch for real-OS validation (see the module docstring). CI sets it
# or passes --real-os; a local run defaults to the hermetic path.
REAL_OS_ENV = "KYLINKEYSTORE_RUN_REAL_OS"
REAL_OS_SKIP_REASON = (
    "real-OS validation is opt-in; pass --real-os or set %s=1" % REAL_OS_ENV)
# Cases that never load the core: artifact integrity inspects build output and
# the Go probe only builds a no-CGO module, which must fail closed.
STORE_FREE_CASES = frozenset({"E2E-20", "E2E-21"})

TEMP_DIRS: list[Path] = []


# ---------------------------------------------------------------------------
# Host and library resolution
# ---------------------------------------------------------------------------


def host_slug() -> str:
    """The native core slice slug for this host (plan §3 platforms)."""
    machine = platform.machine().lower()
    arch = "arm64" if machine in ("arm64", "aarch64") else "x64"
    if sys.platform == "win32":
        return "windows-" + arch
    if sys.platform == "darwin":
        return "darwin-" + arch
    return "linux-" + arch


def shared_name() -> str:
    return {
        "win32": "kylinkeystore.dll",
        "darwin": "libkylinkeystore.dylib",
    }.get(sys.platform, "libkylinkeystore.so")


def temp_dir(prefix: str) -> Path:
    path = Path(tempfile.mkdtemp(prefix="kylinkeystore-e2e-" + prefix + "-"))
    TEMP_DIRS.append(path)
    return path


def newest_slice() -> Path | None:
    """The newest packaged core slice for this host in build/dist."""
    candidates = sorted(DIST.glob("kylinkeystore-*-%s.tar.gz" % host_slug()))
    return candidates[-1] if candidates else None


def extract_slice(archive: Path) -> tuple[Path, dict]:
    """Extract a packaged core slice; return (library path, metadata)."""
    destination = temp_dir("slice")
    with tarfile.open(archive, "r:gz") as bundle:
        try:
            bundle.extractall(destination, filter="data")
        except TypeError:  # Python < 3.12 has no extraction filter
            bundle.extractall(destination)
    library = destination / "lib" / shared_name()
    if not library.is_file():
        raise RuntimeError("no lib/%s in %s" % (shared_name(), archive.name))
    meta_path = destination / (PRODUCT + ".json")
    meta = json.loads(meta_path.read_text(encoding="utf-8")) if meta_path.is_file() else {}
    return library, meta


def resolve_library(mode: str, no_build: bool,
                    explicit_path: str | None = None) -> tuple[Path, str]:
    """Resolve the core library under test; return (path, provenance)."""
    if explicit_path:
        path = Path(explicit_path).resolve()
        if not path.is_file():
            raise SystemExit("explicit core library does not exist: %s" % path)
        return path, "--library"

    if mode in ("auto", "packaged"):
        archive = newest_slice()
        if archive is not None:
            library, _ = extract_slice(archive)
            return library, "packaged:" + archive.name
        if mode == "packaged":
            raise SystemExit(
                "no packaged %s slice in build/dist; run "
                "`python scripts/build.py build --platform %s --lang rust` "
                "then `package --platform %s`" % (host_slug(), host_slug(), host_slug()))

    env = clean_environment(os.environ)
    if not no_build:
        return conf.build_core(env), "app-owned-bundle"
    library = conf.stage_bundle_library(conf.core_library())
    return library, "app-owned-bundle"


# -------------------------------------------------------------------------
# Probe helpers
# -------------------------------------------------------------------------


def python_env(library: Path, extra: dict[str, str] | None = None) -> dict[str, str]:
    """Build a clean child env; the library is resolved from the staged bundle."""
    env = clean_environment(os.environ)
    env["PYTHONPATH"] = str(PYTHON_WRAPPER)
    if extra:
        env.update(extra)
    return env


def run_python(script: str, library: Path, extra: dict[str, str] | None = None):
    return subprocess.run(
        [sys.executable, "-c", script],
        env=python_env(library, extra),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )


def probe_wrong_library() -> tuple[bool, str]:
    """E2E-01: an explicit missing-library path must fail closed, not fall back."""
    bogus = temp_dir("bogus") / "does-not-exist" / shared_name()
    script = (
        "import sys\n"
        "import kylinkeystore as ks\n"
        "ks.set_library_path(%r)\n" % str(bogus) +
        "try:\n"
        "    ks.backend_name()\n"
        "except ks.KylinKeystoreError as exc:\n"
        "    print('error %s %s' % (exc.code, exc.op))\n"
        "    sys.exit(2 if exc.code == 'backend_unavailable' and exc.op == 'load' else 3)\n"
        "print('unexpected success')\n"
        "sys.exit(1)\n"
    )
    try:
        result = run_python(script, bogus)
    except subprocess.TimeoutExpired:
        return False, "missing-library probe timed out"
    if result.returncode != 2:
        return False, "exit %d (want 2) for an explicit missing-library path" % result.returncode
    if "error backend_unavailable load" not in result.stdout:
        return False, "missing-library probe did not report backend_unavailable/load"
    return True, "explicit missing-library path -> backend_unavailable(op=load), exit 2"


def probe_invalid_utf8(library: Path, name: str) -> tuple[bool, str]:
    """E2E-12: a lone surrogate is rejected before the keystore is touched."""
    script = "name = %r\n" % name + """
import sys
import kylinkeystore as ks
try:
    ks.set(name, '\\ud800')
except ks.KylinKeystoreError as exc:
    if exc.code != 'invalid_utf8':
        print('error %s' % exc.code)
        sys.exit(1)
else:
    print('accepted invalid UTF-8')
    sys.exit(1)
ks.set(name + '.ok', 'valid')
assert ks.get(name + '.ok').expose() == 'valid'
ks.delete(name + '.ok')
print('ok')
"""
    result = run_python(script, library)
    if result.returncode != 0 or "ok" not in result.stdout.split():
        return False, "invalid-UTF-8 probe failed: %s" % _short(result)
    return True, "lone surrogate -> invalid_utf8; valid calls still work"


def probe_redaction(library: Path, name: str) -> tuple[bool, str]:
    """E2E-14: str/repr/format never render a stored value."""
    script = "sentinel = %r\nname = %r\n" % (SENTINEL, name) + """
import sys
import kylinkeystore as ks
ks.set(name, sentinel)
secret = ks.get(name)
rendered = [str(secret), repr(secret), '%s' % secret, f'{secret!r}']
assert secret.expose() == sentinel
assert all(sentinel not in text for text in rendered), 'masking failure'
ks.delete(name)
print('masked', len(rendered))
"""
    result = run_python(script, library)
    if result.returncode != 0:
        return False, "redaction probe failed: %s" % _short(result)
    if SENTINEL in result.stdout or SENTINEL in result.stderr:
        return False, "a rendering surface leaked the value"
    return True, "str/repr/format all mask the value"


def _short(result: subprocess.CompletedProcess) -> str:
    text = (result.stderr or result.stdout or "").strip().replace("\n", " ")
    return text[-180:] if text else "no output"


def probe_thread_last_error(library: Path, names: tuple[str, str]) -> tuple[bool, str]:
    """E2E-16: last_error is thread-local, not a process-global slot."""
    library_text = str(library)
    name_a, name_b = names

    def worker(name: str) -> str:
        lib = ctypes.CDLL(library_text)
        lib.kylinkeystore_get.argtypes = [
            ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
            ctypes.POINTER(ctypes.c_size_t),
        ]
        lib.kylinkeystore_get.restype = ctypes.c_int
        lib.kylinkeystore_last_error.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
        lib.kylinkeystore_last_error.restype = ctypes.c_int

        out = ctypes.create_string_buffer(16)
        length = ctypes.c_size_t(0)
        lib.kylinkeystore_get(name.encode("utf-8"), out, len(out), ctypes.byref(length))
        detail = ctypes.create_string_buffer(512)
        lib.kylinkeystore_last_error(detail, len(detail))
        return detail.value.decode("utf-8", errors="replace")

    details: dict[str, str] = {}

    def run(name: str) -> None:
        details[name] = worker(name)

    threads = [threading.Thread(target=run, args=(name,)) for name in (name_a, name_b)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=30)

    if len(details) != 2:
        return False, "a probe thread did not return"
    for own, other in ((name_a, name_b), (name_b, name_a)):
        if own not in details[own]:
            return False, "thread %s did not see its own failure" % own
        if other in details[own]:
            return False, "thread %s saw %s's failure (last_error is not thread-local)" % (own, other)
    return True, "each thread observed only its own failure"


# ---------------------------------------------------------------------------------
# Cases that need the language runners
# -------------------------------------------------------------------------


class LanguageSet:
    """One started RPC runner per requested language."""

    def __init__(self, languages: list[str], env: dict[str, str]):
        self.env = env
        self.runners: dict[str, conf.RpcRunner] = {}
        self.errors: dict[str, str] = {}
        for lang in languages:
            try:
                runner = conf.RUNNERS[lang](env)
                runner.start()
                self.runners[lang] = runner
            except Exception as exc:  # noqa: BLE001 - reported per language
                self.errors[lang] = str(exc)

    def close(self) -> None:
        for runner in self.runners.values():
            runner.stop()

    def started(self) -> list[str]:
        return sorted(self.runners)


def run_fixture_case(
    languages: LanguageSet, case: dict, namespace: str, run_id: str
) -> tuple[str, str]:
    """Run one shared fixture case across every started language."""
    failures = list(languages.errors.items())
    steps = 0
    for lang in languages.started():
        runner = languages.runners[lang]
        names, problems = conf.run_case(runner, case, namespace, run_id)
        conf.cleanup(runner, names)
        steps += len(case["steps"])
        if problems:
            failures.append((lang, "; ".join(problems)))
    if failures:
        detail = "; ".join("%s: %s" % item for item in failures)
        return "fail", detail[:220]
    return "pass", "%d steps across %d languages" % (steps, len(languages.started()))


def exists_probe(
    languages: LanguageSet, namespace: str, run_id: str
) -> tuple[str, str]:
    """E2E-07: exists is 1/0 for present/absent entries in every language."""
    failures = list(languages.errors.items())
    token = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8]
    for lang in languages.started():
        runner = languages.runners[lang]
        name = "%s.exists.%s.%s" % (namespace, token, lang.replace("-", ""))
        try:
            runner.request({"op": "delete", "name": name})
            if runner.request({"op": "exists", "name": name}).get("exists") is not False:
                failures.append((lang, "exists=true before a write"))
                continue
            runner.request({"op": "set", "name": name, "value": "present"})
            if runner.request({"op": "exists", "name": name}).get("exists") is not True:
                failures.append((lang, "exists!=true after a write"))
                continue
            runner.request({"op": "delete", "name": name})
            if runner.request({"op": "exists", "name": name}).get("exists") is not False:
                failures.append((lang, "exists=true after a delete"))
        except Exception as exc:  # noqa: BLE001 - reported per language
            failures.append((lang, "runner error: %s" % exc))
    if failures:
        return "fail", "; ".join("%s: %s" % item for item in failures)[:220]
    return "pass", "1/0 semantics across %d languages" % len(languages.started())


def interop_matrix(
    languages: LanguageSet, namespace: str, run_id: str
) -> tuple[str, str, list[str]]:
    """E2E-13: every writer's value is readable by every other language."""
    started = languages.started()
    if languages.errors:
        return "fail", "requested language(s) failed to start: %s" % "; ".join(
            "%s: %s" % item for item in languages.errors.items()), []
    if sys.platform == "darwin":
        # Plan §7 R9: a macOS Keychain item is readable only by the creating
        # app identity, so cross-binary interop needs a shared access group (or
        # a same-process-family probe) that this checkout does not provide.
        return "skip", "macOS Keychain is per-app (plan R9); cross-language matrix unverified", []
    if len(started) < 2:
        return "skip", "need at least two started languages for an interop matrix", []
    failures: list[str] = []
    rows: list[str] = []
    token = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:10]

    def pair(writer: str, reader: str) -> str:
        if writer == reader:
            return "self"
        name = "%s.interop.%s.%s.%s" % (namespace, token, writer.replace("-", ""), reader.replace("-", ""))
        value = "value-%s-to-%s-%s" % (writer, reader, token)
        try:
            writer_runner = languages.runners[writer]
            reader_runner = languages.runners[reader]
            writer_runner.request({"op": "set", "name": name, "value": value})
            response = reader_runner.request({"op": "get", "name": name})
            if not response.get("ok"):
                return "fail: get error %r" % (response.get("error"),)
            got = response.get("value")
            if got != value:
                return "fail: read back %s bytes, want %d" % (
                    len(got) if isinstance(got, str) else "no", len(value))
            exists = reader_runner.request({"op": "exists", "name": name}).get("exists")
            if exists is not True:
                return "fail: exists=%r after a write" % (exists,)
            writer_runner.request({"op": "delete", "name": name})
            after = reader_runner.request({"op": "get", "name": name})
            if after.get("ok") or after.get("error") != "not_found":
                return "fail: entry survived delete (ok=%r error=%r)" % (
                    after.get("ok"), after.get("error"))
            return "pass"
        except Exception as exc:  # noqa: BLE001 - recorded as a matrix failure
            return "fail: runner error: %s" % exc

    # Pairs run sequentially: one RPC runner is one stdin/stdout pipe, and
    # concurrent requests to the same language would interleave replies.
    for writer in started:
        for reader in started:
            if writer == reader:
                continue
            result = pair(writer, reader)
            rows.append("interop writer=%s reader=%s result=%s" % (writer, reader, result))
            if not result.startswith("pass"):
                failures.append("%s->%s: %s" % (writer, reader, result))

    if failures:
        return "fail", "; ".join(failures)[:220], rows
    return "pass", "%d directed pairs" % len(rows), rows


def two_process_concurrency(
    env: dict[str, str], namespace: str, run_id: str
) -> tuple[bool, str]:
    """E2E-18: two independent processes write, read and delete distinct names."""
    first = conf.python_runner(env)
    second = conf.python_runner(env)
    names = ("%s.multi.a.%s" % (namespace, run_id), "%s.multi.b.%s" % (namespace, run_id))
    values = ("alpha-" + run_id, "bravo-" + run_id)
    try:
        first.start()
        second.start()
    except Exception as exc:  # noqa: BLE001 - reported as a failure
        first.stop()
        second.stop()
        return False, "cannot start a second process: %s" % exc

    def cycle(runner: conf.RpcRunner, own: str, own_value: str, other: str,
              other_value: str) -> str | None:
        for _ in range(6):
            response = runner.request({"op": "set", "name": own, "value": own_value})
            if not response.get("ok"):
                return "set failed: %r" % (response.get("error"),)
            response = runner.request({"op": "get", "name": own})
            if not response.get("ok") or response.get("value") != own_value:
                return "get did not return its own value"
            response = runner.request({"op": "get", "name": other})
            # The other process may legitimately have written its own entry; it
            # must never carry a corrupted or cross-assigned value.
            if response.get("ok") and response.get("value") != other_value:
                return "read the other process's entry with a wrong value"
            if not response.get("ok") and response.get("error") != "not_found":
                return "reading the other process failed with %r" % (response.get("error"),)
        response = runner.request({"op": "delete", "name": own})
        if not response.get("ok"):
            return "delete failed: %r" % (response.get("error"),)
        return None

    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            a = pool.submit(cycle, first, names[0], values[0], names[1], values[1])
            b = pool.submit(cycle, second, names[1], values[1], names[0], values[0])
            problems = [problem for problem in (a.result(), b.result()) if problem]
        if problems:
            return False, "; ".join(problems)
        return True, "two processes interleaved 6 rounds without interference"
    except Exception as exc:  # noqa: BLE001 - reported as a failure
        return False, "concurrency probe error: %s" % exc
    finally:
        for runner, name in ((first, names[0]), (second, names[1])):
            try:
                runner.request({"op": "delete", "name": name})
            except Exception:  # noqa: BLE001 - cleanup must not mask the result
                pass
        first.stop()
        second.stop()


def error_text_probe(languages: LanguageSet, namespace: str, run_id: str) -> tuple[str, str]:
    """E2E-15: failure text names the entry and the kind, never the value."""
    failures = list(languages.errors.items())
    token = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8]
    for lang in languages.started():
        runner = languages.runners[lang]
        name = "%s.errortext.%s.%s" % (namespace, token, lang.replace("-", ""))
        payload = {"op": "set", "name": name, "value": SENTINEL + "\u0000tail"}
        try:  # noqa: BLE001 - every runner must reject this
            response = runner.request(payload)
        except Exception as exc:  # noqa: BLE001
            failures.append((lang, "runner error: %s" % exc))
            continue
        if response.get("ok"):
            failures.append((lang, "accepted an embedded NUL"))
            continue
        if response.get("error") != "invalid_arg":
            failures.append((lang, "error %r, want invalid_arg" % (response.get("error"),)))
            continue
        message = str(response.get("message", ""))
        if SENTINEL in message:
            failures.append((lang, "last_error leaked the value"))
            continue
        missing = runner.request({"op": "get", "name": name})
        if missing.get("ok") or missing.get("error") != "not_found":
            failures.append((lang, "missing get returned %r" % (missing.get("error"),)))
            continue
        runner.request({"op": "delete", "name": name})
    if failures:
        return "fail", "; ".join("%s: %s" % item for item in failures)[:220]
    return "pass", "%d languages: invalid_arg + not_found, no value in the text" % len(languages.started())


def last_error_text_probe(library: Path, name: str) -> tuple[bool, str]:
    """E2E-15 at the C ABI: last_error names the entry and the failure kind only."""
    lib = ctypes.CDLL(str(library))
    lib.kylinkeystore_get.argtypes = [
        ctypes.c_char_p, ctypes.c_char_p, ctypes.c_size_t,
        ctypes.POINTER(ctypes.c_size_t),
    ]
    lib.kylinkeystore_get.restype = ctypes.c_int
    lib.kylinkeystore_last_error.argtypes = [ctypes.c_char_p, ctypes.c_size_t]
    lib.kylinkeystore_last_error.restype = ctypes.c_int

    out = ctypes.create_string_buffer(16)
    length = ctypes.c_size_t(0)
    code = lib.kylinkeystore_get(name.encode("utf-8"), out, len(out), ctypes.byref(length))
    detail = ctypes.create_string_buffer(512)
    lib.kylinkeystore_last_error(detail, len(detail))
    text = detail.value.decode("utf-8", errors="replace")
    if code != 3:  # not_found
        return False, "missing get returned ABI code %d, want 3" % code
    if name not in text:
        return False, "last_error does not name the entry"
    if "not found" not in text:
        return False, "last_error does not name the failure kind"
    return True, "last_error names the entry and not_found"


# -------------------------------------------------------------------------------
# Cases that inspect artifacts / the host
# -------------------------------------------------------------------------------


def find_dumpbin() -> Path | None:
    direct = shutil.which("dumpbin")
    if direct:
        return Path(direct)
    roots = []
    for variable in ("ProgramFiles", "ProgramFiles(x86)"):
        value = os.environ.get(variable)
        if value:
            roots.append(Path(value) / "Microsoft Visual Studio")
    for root in roots:
        if not root.is_dir():
            continue
        for candidate in sorted(root.glob("**/VC/Tools/MSVC/**/bin/Hostx64/x64/dumpbin.exe")):
            return candidate
    return None


def native_symbols(library: Path) -> set[str]:
    """List the kylinkeystore_* exports of a native shared library."""
    if sys.platform == "win32":
        dumpbin = find_dumpbin()
        if dumpbin is None:
            raise RuntimeError("dumpbin not found; MSVC Build Tools are required for E2E-19")
        result = subprocess.run(
            [str(dumpbin), "/nologo", "/exports", str(library)],
            capture_output=True, text=True, encoding="utf-8", timeout=120)
        if result.returncode != 0:
            raise RuntimeError("dumpbin failed: %s" % _short(result))
        text = result.stdout
    elif sys.platform == "darwin":
        result = subprocess.run(
            ["nm", "-gU", str(library)], capture_output=True, text=True,
            encoding="utf-8", timeout=120)
        text = result.stdout
        if result.returncode != 0:
            raise RuntimeError("nm failed: %s" % _short(result))
    else:
        result = subprocess.run(
            ["nm", "-D", "--defined-only", str(library)], capture_output=True, text=True,
            encoding="utf-8", timeout=120)
        text = result.stdout
        if result.returncode != 0:
            raise RuntimeError("nm failed: %s" % _short(result))
    # Mach-O prefixes C symbols with `_`, so a leading `\b` would reject every
    # symbol on macOS; only disallow an alphanumeric prefix instead.
    return set(re.findall(r"(?<![A-Za-z0-9])kylinkeystore_[A-Za-z0-9_]+\b", text))


def symbol_parity(library: Path) -> tuple[str, str]:
    """E2E-19: exactly the six C ABI symbols are exported."""
    try:
        found = native_symbols(library)
    except Exception as exc:  # noqa: BLE001 - only a missing tool is a host blocker
        text = str(exc)
        if "not found" in text or "No such file" in text:
            return "skip", text
        return "fail", text
    missing = sorted(EXPECTED_C_SYMBOLS - found)
    extra = sorted(found - EXPECTED_C_SYMBOLS)
    if missing or extra:
        return "fail", "missing=%s extra=%s" % (missing, extra)
    return "pass", "six C ABI symbols exported"


def header_contract() -> tuple[bool, str]:
    """E2E-19: the Rust header-contract test agrees with the C header."""
    env = os.environ.copy()
    shared_target = REPO_ROOT / "build" / host_slug() / "release" / "obj" / "cargo"
    env["CARGO_TARGET_DIR"] = str(
        shared_target if shared_target.is_dir() else temp_dir("cargo-target"))
    result = subprocess.run(
        ["cargo", "test", "--quiet", "-p", "kylinkeystore", "--test", "abi_header_contract"],
        cwd=str(REPO_ROOT), env=env, capture_output=True, text=True,
        encoding="utf-8", timeout=600)
    if result.returncode != 0:
        return False, "cargo test abi_header_contract failed: %s" % _short(result)
    return True, "cargo test -p kylinkeystore --test abi_header_contract green"


PLATFORM_SLUGS = (
    "darwin-x64", "darwin-arm64", "linux-x64", "windows-x64",
    "ios-arm64", "android-arm64", "ohos-arm64",
)


def expected_platform(slug: str) -> str:
    """Platform an asset's metadata must name.

    `<language>-any` wrappers are platform-independent; a platform-bound
    wrapper (`arkts-ohos-arm64`) names the platform suffix, not the whole
    slot, so match the longest known platform slug.
    """
    if slug.endswith("-any"):
        return "any"
    for platform in sorted(PLATFORM_SLUGS, key=len, reverse=True):
        if slug == platform or slug.endswith("-" + platform):
            return platform
    return slug


def slot_of(filename: str) -> tuple[str, str] | None:
    """Return (version, slot) for a `kylinkeystore-<version>-<slot>.tar.gz`."""
    if not filename.startswith("kylinkeystore-") or not filename.endswith(".tar.gz"):
        return None
    body = filename[len("kylinkeystore-"):-len(".tar.gz")]
    # Longest-first: `arkts-ohos-arm64` also ends with `-ohos-arm64`, and the
    # shorter slot would mis-parse the version as `v0.1.0-arkts`.
    for slot in sorted(SLOTS, key=len, reverse=True):
        if body.endswith("-" + slot):
            version = body[: -len(slot) - 1]
            if version:
                return version, slot
    return None


def artifact_integrity() -> tuple[str, str]:
    """E2E-20: sidecar digest and in-package metadata agree with the asset."""
    archives = sorted(DIST.glob("kylinkeystore-*.tar.gz"))
    if not archives:
        return "skip", "build/dist has no assets; run build + package first"
    failures: list[str] = []
    checked = 0
    for archive in archives:
        parsed = slot_of(archive.name)
        if parsed is None:
            failures.append("%s: filename does not map to a declared slot" % archive.name)
            continue
        version, slot = parsed
        sidecar = archive.with_suffix(archive.suffix + ".sha256")
        if not sidecar.is_file():
            failures.append("%s: missing .sha256 sidecar" % archive.name)
            continue
        fields = sidecar.read_text(encoding="utf-8").split()
        digest = hashlib.sha256(archive.read_bytes()).hexdigest()
        if len(fields) != 2 or fields[0].lower() != digest or fields[1] != archive.name:
            failures.append("%s: sidecar digest/name mismatch" % archive.name)
            continue
        try:
            with tarfile.open(archive, "r:gz") as bundle:
                meta_name = PRODUCT + ".json"
                member = next((item for item in bundle.getmembers() if item.name == meta_name), None)
                if member is None:
                    failures.append("%s: no %s" % (archive.name, meta_name))
                    continue
                meta = json.loads(bundle.extractfile(member).read().decode("utf-8"))
                names = {item.name for item in bundle.getmembers() if item.isfile()}
                for entry in meta.get("files", []):
                    if entry["path"] not in names:
                        failures.append("%s: metadata lists missing %s" % (archive.name, entry["path"]))
                        continue
                    payload = bundle.extractfile(entry["path"]).read()
                    if hashlib.sha256(payload).hexdigest() != entry["sha256"]:
                        failures.append("%s: %s digest mismatch" % (archive.name, entry["path"]))
        except (tarfile.TarError, KeyError, json.JSONDecodeError) as exc:
            failures.append("%s: unreadable metadata (%s)" % (archive.name, exc))
            continue
        if meta.get("product") != PRODUCT:
            failures.append("%s: product %r" % (archive.name, meta.get("product")))
        if meta.get("version") != version:
            failures.append("%s: version %r, want %r" % (archive.name, meta.get("version"), version))
        expected = expected_platform(slot)
        if expected not in (meta.get("platforms") or []):
            failures.append("%s: platforms %r, want %r" % (
                archive.name, meta.get("platforms"), expected))
        checked += 1
    if failures:
        return "fail", "; ".join(failures)[:240]
    return "pass", "verified %d asset(s) (sidecar + metadata)" % checked


def go_fail_closed_no_cgo(namespace: str, run_id: str) -> tuple[str, str]:
    """E2E-21 (R5): a CGO_ENABLED=0 Go build must fail closed, not fall back.

    Builds a throwaway module that depends on ``wrappers/go`` and calls ``Get``
    with ``CGO_ENABLED=0``. The only acceptable outcome is
    ``backend_unavailable`` from the load step; a success means a second
    storage backend came back.
    """
    if sys.platform == "win32":
        return "skip", "Windows loads the C ABI through syscall (no cgo needed); R5 changes Unix only"
    go = shutil.which("go")
    if go is None:
        return "skip", "no `go` on PATH"
    wrapper = REPO_ROOT / "wrappers" / "go"
    with tempfile.TemporaryDirectory(prefix="kk-e2e21-") as tmp:
        root = Path(tmp)
        (root / "go.mod").write_text(
            "module e2e21\n\ngo 1.22\n\n"
            "require gitee.com/KylinLab/KylinKeystore/wrappers/go v0.0.0\n\n"
            "replace gitee.com/KylinLab/KylinKeystore/wrappers/go => %s\n"
            % wrapper.as_posix(),
            encoding="utf-8")
        (root / "main.go").write_text(
            "package main\n\n"
            "import (\n"
            "\t\"fmt\"\n"
            "\t\"os\"\n\n"
            "\tks \"gitee.com/KylinLab/KylinKeystore/wrappers/go/kylinkeystore\"\n"
            ")\n\n"
            "func main() {\n"
            "\tif _, err := ks.Get(%s); err != nil {\n"
            "\t\tfmt.Print(err)\n"
            "\t\treturn\n"
            "\t}\n"
            "\tfmt.Print(\"unexpected success\")\n"
            "\tos.Exit(1)\n"
            "}\n" % json.dumps("%s.e2e21.%s" % (namespace, run_id)),
            encoding="utf-8")
        env = os.environ.copy()
        env["CGO_ENABLED"] = "0"
        env["GOFLAGS"] = "-mod=mod"
        env["GOPROXY"] = "off"
        completed = subprocess.run(
            [go, "run", "."], cwd=root, env=env,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        text = (completed.stdout + completed.stderr).strip()
        if completed.returncode != 0:
            return "fail", "no-cgo probe exited %d: %s" % (
                completed.returncode, text[-240:])
        if "backend_unavailable" not in text or "pure-Go fallback" not in text:
            return "fail", "no-cgo probe did not fail closed: %s" % text[-240:]
        return "pass", "CGO_ENABLED=0 -> backend_unavailable (no pure-Go fallback)"


def fail_closed_linux(library: Path, namespace: str, run_id: str) -> tuple[str, str]:
    """E2E-17: no Secret Service and no pass -> backend_unavailable, no fallback."""
    if not sys.platform.startswith("linux"):
        return "skip", "Linux-only case (no Secret Service / pass on this host)"
    dbus_run_session = shutil.which("dbus-run-session")
    if dbus_run_session is None:
        return "skip", "dbus-run-session is not installed"
    if shutil.which("pass") is not None:
        return "skip", "the host has `pass`; the no-password-store precondition cannot be proven"
    name = "%s.failclosed.%s" % (namespace, run_id)
    script = "name = %r\n" % name + """
import sys
import kylinkeystore as ks
codes = {}
for op in ('set', 'get', 'exists'):
    try:
        if op == 'set':
            ks.set(name, 'x')
        else:
            getattr(ks, op)(name)
    except ks.KylinKeystoreError as exc:
        codes[op] = exc.code
    else:
        codes[op] = 'ok'
print('backend', ks.backend_name())
print('codes', ','.join('%s=%s' % item for item in sorted(codes.items())))
sys.exit(0 if all(code == 'backend_unavailable' for code in codes.values()) else 1)
"""
    # `pass` was verified absent above, but a DEFAULT session bus is not
    # enough: a host that ships an activatable provider still answers
    # org.freedesktop.secrets on demand (this fleet's hub carries
    # gnome-keyring, whose /usr/share/dbus-1/services/org.freedesktop.secrets.service
    # is activated by the session bus), so the "no Secret Service" precondition
    # would never hold. Run the probe on a bus whose configuration declares NO
    # <servicedir>: the name then resolves to ServiceUnknown, which is exactly
    # the session this case is defined on. The environment keeps a normal PATH
    # so dbus-run-session can exec dbus-daemon.
    env = python_env(library)
    with tempfile.TemporaryDirectory(prefix="kylinkeystore-e2e-nosvc-") as busdir:
        bus_conf = Path(busdir) / "no-services.conf"
        bus_conf.write_text(
            "<!DOCTYPE busconfig PUBLIC"
            ' "-//freedesktop//DTD D-Bus Bus Configuration 1.0//EN"\n'
            ' "http://www.freedesktop.org/standards/dbus/1.0/busconfig.dtd">\n'
            "<busconfig>\n"
            "  <type>session</type>\n"
            "  <keep_umask/>\n"
            "  <listen>unix:tmpdir=/tmp</listen>\n"
            "  <auth>EXTERNAL</auth>\n"
            '  <policy context="default">\n'
            '    <allow send_destination="*" eavesdrop="true"/>\n'
            '    <allow eavesdrop="true"/>\n'
            '    <allow own="*"/>\n'
            "  </policy>\n"
            "</busconfig>\n",
            encoding="utf-8",
        )
        result = subprocess.run(
            [dbus_run_session, "--config-file=%s" % bus_conf,
             sys.executable, "-c", script],
            env=env, capture_output=True, text=True, encoding="utf-8", timeout=120)
    if result.returncode != 0:
        return "fail", "no-keyring probe did not fail closed: %s" % _short(result)
    if not all("%s=backend_unavailable" % op in result.stdout for op in ("set", "get", "exists")):
        return "fail", "not every operation reported backend_unavailable"
    return "pass", "set/get/exists fail closed without a keyring backend"


def windows_size_boundary(env: dict[str, str], namespace: str, run_id: str) -> tuple[str, str]:
    """E2E-22: values near the Credential Manager limit round-trip or fail stably."""
    if sys.platform != "win32":
        return "skip", "Windows Credential Manager case"
    runner = conf.python_runner(env)
    try:
        runner.start()
    except Exception as exc:  # noqa: BLE001 - reported as the case result
        return "fail", "cannot start runner: %s" % exc
    token = hashlib.sha256(run_id.encode("utf-8")).hexdigest()[:8]
    results: list[str] = []
    try:
        for size in (1024, 1200, 2048):
            name = "%s.size.%s.%d" % (namespace, token, size)
            value = ("k%d-" % size + hashlib.sha256((token + str(size)).encode()).hexdigest() * 80)[:size]
            response = runner.request({"op": "set", "name": name, "value": value})
            if response.get("ok"):
                back = runner.request({"op": "get", "name": name})
                if not back.get("ok") or back.get("value") != value:
                    return "fail", "%d-byte value did not round-trip exactly" % size
                results.append("%d=round-trip" % size)
            else:
                error = response.get("error")
                if size < 2048:
                    return "fail", "%d-byte value (below the documented limit) failed with %r" % (
                        size, error)
                if error not in ("other", "buffer_too_small"):
                    return "fail", "%d-byte value failed with undocumented %r" % (size, error)
                results.append("%d=%s" % (size, error))
            runner.request({"op": "delete", "name": name})
        # The process must still work after a boundary failure.
        probe = "%s.size.alive.%s" % (namespace, token)
        response = runner.request({"op": "set", "name": probe, "value": "alive"})
        if not response.get("ok"):
            return "fail", "runner unusable after the boundary probe"
        runner.request({"op": "delete", "name": probe})
    except Exception as exc:  # noqa: BLE001 - reported as the case result
        return "fail", "boundary probe error: %s" % exc
    finally:
        runner.stop()
    return "pass", "1024/1200/2048: " + ", ".join(results)


# -------------------------------------------------------------------------
# E2E-23: mobile samples
# -------------------------------------------------------------------------


def android_device_ready() -> bool:
    """One attached emulator/device is enough for the Android samples."""
    if not shutil.which("adb"):
        return False
    try:
        listing = subprocess.run(["adb", "devices"], capture_output=True,
                                 text=True, timeout=30).stdout
    except (OSError, subprocess.TimeoutExpired):
        return False
    return any(line.strip().endswith("\tdevice") or " device " in line
               for line in listing.splitlines()[1:] if line.strip())


def run_mobile_sample(sample: str, timeout: int = 1800) -> tuple[str, str]:
    """Run one sample's `run.sh`; it must report a passing E2E-23 self-test."""
    directory = REPO_ROOT / "examples" / "samples" / sample
    script = directory / "run.sh"
    if not script.is_file():
        return "fail", "%s: run.sh missing" % sample
    try:
        result = subprocess.run(
            [str(script)], cwd=str(directory), capture_output=True, text=True,
            encoding="utf-8", errors="replace", timeout=timeout,
            env=os.environ.copy())
    except subprocess.TimeoutExpired:
        return "fail", "%s: timed out after %d min" % (sample, timeout // 60)
    except OSError as error:
        return "fail", "%s: cannot run run.sh (%s)" % (sample, error)
    output = (result.stdout or "") + "\n" + (result.stderr or "")
    # Every run.sh uses exit 2 for "this host cannot run the sample" (missing
    # slice or no attached simulator/emulator); that is a documented deferral,
    # not a test failure. Never let it mask an explicit `result=fail`.
    if result.returncode == 2 and "result=fail" not in output:
        reason = [line.strip() for line in output.splitlines() if line.strip()]
        return "skip", "%s: %s" % (
            sample, reason[-1] if reason else "run.sh reported a host blocker")
    reported = re.findall(
        r"case=E2E-(\d+) result=(pass|fail|skip) reason=(\S+)", output)
    dart_pass = re.search(r"E2E-23 PASS (\d+)/(\d+)", output)
    failing = [case for case, status, _ in reported if status != "pass"]
    if failing:
        detail = [reason for case, status, reason in reported if status != "pass"]
        return "fail", "%s: %s failed (%s)" % (sample, ", ".join(failing), detail[0])
    if result.returncode != 0:
        tail = [line for line in output.splitlines() if "FAIL" in line or "error:" in line]
        return "fail", "%s: exit %d%s" % (
            sample, result.returncode, (": " + tail[-1]) if tail else "")
    if reported:
        return "pass", "%s: %d cases" % (sample, len(reported))
    if dart_pass:
        passed, total = int(dart_pass.group(1)), int(dart_pass.group(2))
        if passed == total and total >= MOBILE_CASES:
            return "pass", "%s: %d/%d cases" % (sample, passed, total)
        return "fail", "%s: reported %d/%d cases" % (sample, passed, total)
    return "fail", "%s: no E2E-23 report in the output" % sample


def mobile_smoke() -> tuple[str, str, list[str]]:
    """E2E-23: drive every mobile sample this host can build; skip explicitly."""
    if os.environ.get("KYLINKEYSTORE_SKIP_MOBILE_E2E"):
        return "skip", "mobile samples disabled by KYLINKEYSTORE_SKIP_MOBILE_E2E", []
    rows: list[str] = []
    failures: list[str] = []
    attempted = 0
    passed = 0

    if sys.platform == "darwin" and shutil.which("xcrun") and shutil.which("xcodebuild"):
        if shutil.which("xcodegen"):
            attempted += 1
            status, detail = run_mobile_sample(MOBILE_SAMPLES["ios"][0])
        else:
            status, detail = "skip", "xcodegen absent"
        rows.append("mobile ios sample=%s result=%s reason=%s" % (
            MOBILE_SAMPLES["ios"][0], status, detail))
        if status == "fail":
            failures.append(detail)
        elif status == "pass":
            passed += 1

        if shutil.which("flutter"):
            attempted += 1
            status, detail = run_mobile_sample(MOBILE_SAMPLES["ios"][1])
        else:
            status, detail = "skip", "flutter absent"
        rows.append("mobile ios sample=%s result=%s reason=%s" % (
            MOBILE_SAMPLES["ios"][1], status, detail))
        if status == "fail":
            failures.append(detail)
        elif status == "pass":
            passed += 1
    else:
        rows.append("mobile ios sample=- result=skip reason=no-ios-toolchain")

    if android_device_ready():
        for sample in MOBILE_SAMPLES["android"]:
            if sample.endswith("DartTest") and not shutil.which("flutter"):
                rows.append("mobile android sample=%s result=skip reason=flutter_absent" % sample)
                continue
            attempted += 1
            status, detail = run_mobile_sample(sample)
            rows.append("mobile android sample=%s result=%s reason=%s" % (
                sample, status, detail))
            if status == "fail":
                failures.append(detail)
            elif status == "pass":
                passed += 1
    else:
        rows.append("mobile android sample=- result=skip reason=no-android-device")

    if failures:
        return "fail", "; ".join(failures)[:220], rows
    if attempted == 0:
        return "skip", "no mobile toolchain on this host", rows
    if passed == 0:
        # Every attempt was skipped (usually a prebuilt slice is absent): this
        # is a deferral, not a green run.
        return "skip", "no mobile sample could run on this host", rows
    return "pass", "%d mobile sample(s) passed the E2E-23 self-test" % passed, rows


# -------------------------------------------------------------------------
# Orchestration
# -------------------------------------------------------------------------


class Results:
    def __init__(self) -> None:
        self.entries: dict[str, tuple[str, str, bool, list[str]]] = {}

    def record(self, case: str, status: str, reason: str, allowed_skip: bool,
               rows: list[str] | None = None) -> None:
        self.entries[case] = (status, reason, allowed_skip, rows or [])

    def summary(self) -> tuple[int, int, int, int]:
        passed = sum(1 for status, _, _, _ in self.entries.values() if status == "pass")
        failed = sum(1 for status, _, _, _ in self.entries.values() if status == "fail")
        skipped = sum(1 for status, _, _, _ in self.entries.values() if status == "skip")
        unexpected = sum(
            1 for status, _, allowed, _ in self.entries.values()
            if status == "skip" and not allowed)
        return passed, failed, skipped, unexpected


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--lang", action="append", required=True,
                        help="comma-separated language ids (repeatable); e.g. python,node,cpp")
    parser.add_argument("--mode", choices=("auto", "packaged", "in-process"), default="auto",
                        help="which core slice to test (default: packaged if present, else in-process)")
    parser.add_argument("--no-build", action="store_true",
                        help="do not build the core in in-process mode")
    parser.add_argument("--library",
                        help="explicit core library path; it is staged into the "
                             "app-owned bundle and is exclusive")
    parser.add_argument("--case", action="append", default=[], choices=CASE_ORDER,
                        help="run only this case (repeatable)")
    parser.add_argument("--strict", action="store_true",
                        help="fail when a case is skipped for an undocumented host reason")
    parser.add_argument("--real-os", action="store_true",
                        help="load the core and exercise the real OS keystore "
                             "(default: off; KYLINKEYSTORE_RUN_REAL_OS=1 has the same effect)")
    args = parser.parse_args()

    languages: list[str] = []
    for item in args.lang:
        for lang in item.split(","):
            lang = lang.strip()
            if lang and lang not in languages:
                languages.append(lang)
    unknown = [lang for lang in languages if lang not in conf.RUNNERS]
    if unknown:
        raise SystemExit("unknown language: %s (known: %s)" % (", ".join(unknown), ", ".join(sorted(conf.RUNNERS))))

    selected = list(CASE_ORDER)
    if args.case:
        selected = [case for case in CASE_ORDER if case in set(args.case)]

    real_os = args.real_os or os.environ.get(REAL_OS_ENV) == "1"

    if real_os:
        library, provenance = resolve_library(args.mode, args.no_build, args.library)
        # Explicit call-site paths and published packaged slices are external to
        # the app-owned bundle; stage them before any wrapper resolves them.
        # The auto-build debug bundle is already in its own config root.
        if args.library or provenance.startswith("packaged:"):
            library = conf.stage_bundle_library(library)
        env: dict[str, str] | None = clean_environment(os.environ)
        # The Rust runner shells out to cargo; keep its output under the single
        # build root (build/ is gitignored, a stray repo-root target/ is not).
        env.setdefault(
            "CARGO_TARGET_DIR",
            str(REPO_ROOT / "build" / host_slug() / "release" / "obj" / "cargo"))
        print("core: %s (source=%s)" % (library, provenance))
    else:
        library, env = None, None
        print("core: not loaded (%s)" % REAL_OS_SKIP_REASON)
    print("languages: %s" % ", ".join(languages))

    fixture = json.loads(FIXTURES.read_text(encoding="utf-8"))
    cases = {case["name"]: case for case in fixture["cases"]}
    missing_cases = sorted(set(FIXTURE_IDS) - set(cases))
    if missing_cases:
        raise SystemExit("fixture is missing cases: %s" % ", ".join(missing_cases))
    # `namespace_isolation` is run by conformance.py; the E2E harness covers
    # exists semantics directly in E2E-07. Any other unmapped case is drift.
    unwired = sorted(set(cases) - set(FIXTURE_IDS) - {"namespace_isolation"})
    if unwired:
        raise SystemExit("fixture cases not wired into the E2E harness: %s" % ", ".join(unwired))

    results = Results()
    run_id = "%d-%d" % (os.getpid(), time.time_ns())
    namespace = fixture["namespace"]
    language_set = LanguageSet(languages, env) if real_os else None

    try:
        for case in selected:
            if not real_os and case not in STORE_FREE_CASES:
                results.record(case, "skip", REAL_OS_SKIP_REASON, True)
                print("e2e=%s result=skip reason=%s" % (case, REAL_OS_SKIP_REASON))
                continue
            if case in FIXTURE_IDS.values():
                fixture_name = next(name for name, mapped in FIXTURE_IDS.items() if mapped == case)
                status, detail = run_fixture_case(language_set, cases[fixture_name], namespace, run_id)
                results.record(case, status, detail, False)
                print("e2e=%s result=%s reason=%s" % (case, status, detail))
                continue

            allowed_skip = False
            rows: list[str] = []
            if case == "E2E-01":
                if not language_set.runners:
                    status, detail = "fail", "no language runner started"
                else:
                    ok, reason = probe_wrong_library()
                    bad = ["%s: %s" % item for item in language_set.errors.items()]
                    for lang in language_set.started():
                        response = language_set.runners[lang].request({"op": "backend"})
                        if not response.get("ok") or response.get("backend") != "os-keystore":
                            bad.append("%s: %r" % (lang, response))
                    if not ok or bad:
                        status = "fail"
                        detail = "; ".join(bad)[:220] if bad else reason
                    else:
                        status = "pass"
                        detail = "%s; %d runners loaded and reported os-keystore" % (
                            reason, len(language_set.started()))
            elif case == "E2E-07":
                status, detail = exists_probe(language_set, namespace, run_id)
            elif case == "E2E-12":
                ok, detail = probe_invalid_utf8(library, "%s.utf8.%s" % (namespace, run_id))
                status = "pass" if ok else "fail"
            elif case == "E2E-13":
                status, detail, rows = interop_matrix(language_set, namespace, run_id)
                allowed_skip = status == "skip"
            elif case == "E2E-14":
                ok, detail = probe_redaction(library, "%s.redact.%s" % (namespace, run_id))
                status = "pass" if ok else "fail"
            elif case == "E2E-15":
                status, detail = error_text_probe(language_set, namespace, run_id)
                if status == "pass":
                    ok, text = last_error_text_probe(
                        library, "%s.errortext.abi.%s" % (namespace, run_id))
                    if not ok:
                        status, detail = "fail", text
                    else:
                        detail += "; " + text
            elif case == "E2E-16":
                ok, detail = probe_thread_last_error(
                    library, ("%s.thread.a.%s" % (namespace, run_id),
                              "%s.thread.b.%s" % (namespace, run_id)))
                status = "pass" if ok else "fail"
            elif case == "E2E-17":
                status, detail = fail_closed_linux(library, namespace, run_id)
                allowed_skip = status == "skip"
            elif case == "E2E-18":
                ok, detail = two_process_concurrency(env, namespace, run_id)
                status = "pass" if ok else "fail"
            elif case == "E2E-19":
                status, detail = symbol_parity(library)
                allowed_skip = status == "skip"
                if status == "pass":
                    ok, header = header_contract()
                    if not ok:
                        status, detail = "fail", header
                    else:
                        detail += "; " + header
            elif case == "E2E-20":
                status, detail = artifact_integrity()
                allowed_skip = status == "skip"
            elif case == "E2E-21":
                status, detail = go_fail_closed_no_cgo(namespace, run_id)
                allowed_skip = status == "skip"
            elif case == "E2E-22":
                status, detail = windows_size_boundary(env, namespace, run_id)
                allowed_skip = status == "skip"
            elif case == "E2E-23":
                status, detail, rows = mobile_smoke()
                allowed_skip = status == "skip"
            else:  # pragma: no cover - CASE_ORDER is authoritative
                status, detail = "fail", "unknown case"
            results.record(case, status, detail, allowed_skip, rows)
            print("e2e=%s result=%s reason=%s" % (case, status, detail))
            for row in rows:
                print(row)
    finally:
        if language_set is not None:
            language_set.close()

    passed, failed, skipped, unexpected = results.summary()
    print("\ne2e: %d passed, %d failed, %d skipped (%d unexpected)" % (
        passed, failed, skipped, unexpected))
    if args.strict and unexpected:
        print("strict: %d skip(s) are not documented deferrals" % unexpected, file=sys.stderr)
        return 1
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    finally:
        for path in TEMP_DIRS:
            shutil.rmtree(path, ignore_errors=True)
