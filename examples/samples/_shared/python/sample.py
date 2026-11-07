"""KylinKeystore desktop sample — CLI + in-process self-test (Python).

This is the Python implementation shared by `sampleMacPythonTest`,
`sampleWinPythonTest` and `sampleLinuxPythonTest`; each sample folder carries a
two-line `main.py` that imports this module (see `examples/samples/README.md`).

CLI contract (plan §3.1/§3.2):

    --self-test        run E2E-01..E2E-10 and E2E-14/15 in process; the cases that
                       need a second process/language/session are reported as
                       `skip` with the harness that owns them
    --backend          print the backend identifier
    --set <name>       store the value read from **stdin** (never argv)
    --get <name>       print `size=<bytes> sha256=<prefix>` only, never the value
    --delete <name>    delete (missing is not an error)
    --exists <name>    print `exists=true|false`

Exit codes: 0 pass, 1 assertion/operation failure, 2 core library not loadable,
3 backend unavailable. Secret values never reach argv or stdout/stderr.
"""

from __future__ import annotations

import hashlib
import sys
import uuid

import kylinkeystore as ks

MASK = "****"
LONG_VALUE = "k" * 1200
UNICODE_VALUE = "\u5bc6\u94a5-\U0001f511-caf\u00e9-\u00df-\u65e5\u672c\u8a9e"
SENTINEL = "sentinel-do-not-print-7f3a"

USAGE = (
    "usage: main.py --self-test | --backend | --set <name> (value on stdin) | "
    "--get <name> | --delete <name> | --exists <name>"
)


class _Skip(Exception):
    """A case this single-process CLI cannot run; `reason` names its owner."""


def _emit(case: str, result: str, reason: str) -> None:
    print(f"case={case} result={result} reason={reason}", flush=True)


def _case(case: str, body) -> bool:
    """Run one case; return False only when it failed or errored (skip is ok)."""
    try:
        body()
    except _Skip as skip:
        _emit(case, "skip", str(skip) or "skipped")
    except AssertionError:
        _emit(case, "fail", "assertion")
        return False
    except ks.KylinKeystoreError as error:
        _emit(case, "fail", error.code)
        return False
    except Exception:  # noqa: BLE001 - a sample must never crash the matrix
        _emit(case, "fail", "unexpected_error")
        return False
    else:
        _emit(case, "pass", "ok")
    return True


def self_test() -> int:
    namespace = f"kylinkeystore-sample-python-{uuid.uuid4().hex[:12]}"
    created: list[str] = []

    def name(suffix: str) -> str:
        full = f"{namespace}.{suffix}"
        created.append(full)
        return full

    def round_trip(value: str, suffix: str) -> None:
        entry = name(suffix)
        ks.delete(entry)
        assert ks.exists(entry) is False
        ks.set(entry, value)
        assert ks.exists(entry) is True
        assert ks.get(entry).expose() == value
        ks.delete(entry)
        assert ks.exists(entry) is False

    def case_01() -> None:
        assert ks.backend_name(), "backend name is empty"

    def case_02() -> None:
        assert ks.backend_name() == "os-keystore"

    def case_03() -> None:
        round_trip("correct horse battery staple", "round-trip")

    def case_04() -> None:
        entry = name("overwrite")
        ks.set(entry, "first")
        ks.set(entry, "second")
        assert ks.get(entry).expose() == "second"

    def case_05() -> None:
        entry = name("missing")
        ks.delete(entry)
        try:
            ks.get(entry)
        except ks.KylinKeystoreError as error:
            assert error.code == "not_found", error.code
        else:
            raise AssertionError("get of a missing entry must fail")
        assert ks.exists(entry) is False
        ks.set(entry, "usable")
        assert ks.get(entry).expose() == "usable"

    def case_06() -> None:
        entry = name("delete-idempotent")
        ks.delete(entry)
        ks.delete(entry)
        assert ks.exists(entry) is False

    def case_07() -> None:
        present = name("exists-present")
        absent = name("exists-absent")
        ks.set(present, "v")
        ks.delete(absent)
        assert ks.exists(present) is True
        assert ks.exists(absent) is False

    def case_08() -> None:
        entry = name("empty")
        ks.set(entry, "")
        secret = ks.get(entry)
        assert secret.expose() == ""
        assert secret.is_empty()
        assert ks.exists(entry) is True

    def case_09() -> None:
        round_trip(UNICODE_VALUE, "unicode")

    def case_10() -> None:
        round_trip(LONG_VALUE, "long")

    def case_11() -> None:
        entry = name("embedded-nul")
        try:
            ks.set(entry, "a\u0000b")
        except ks.KylinKeystoreError as error:
            assert error.code == "invalid_arg", error.code
        else:
            raise AssertionError("an embedded NUL must be rejected")
        assert ks.exists(entry) is False

    def case_12() -> None:
        entry = name("invalid-utf8")
        try:
            ks.set(entry, "\ud800")
        except ks.KylinKeystoreError as error:
            assert error.code == "invalid_utf8", error.code
        else:
            raise AssertionError("a lone surrogate must be rejected")
        assert ks.exists(entry) is False

    def case_13() -> None:
        raise _Skip("cross_language_harness")

    def case_14() -> None:
        entry = name("masking")
        ks.set(entry, SENTINEL)
        secret = ks.get(entry)
        rendered = (str(secret), repr(secret), f"{secret}")
        assert all(SENTINEL not in text for text in rendered)
        assert all(MASK in text for text in rendered)
        assert not hasattr(secret, "__dict__")

    def case_15() -> None:
        entry = name("error-text")
        ks.set(entry, SENTINEL)
        missing = name("error-text-missing")
        ks.delete(missing)
        try:
            ks.get(missing)
        except ks.KylinKeystoreError as error:
            assert SENTINEL not in str(error)
            assert SENTINEL not in repr(error)
            assert error.code == "not_found"
        else:
            raise AssertionError("a missing entry must report an error")
        try:
            ks.set(missing, SENTINEL + "\u0000")
        except ks.KylinKeystoreError as error:
            assert SENTINEL not in str(error)
            assert error.code == "invalid_arg"

    outcomes = [
        _case("E2E-01", case_01),
        _case("E2E-02", case_02),
        _case("E2E-03", case_03),
        _case("E2E-04", case_04),
        _case("E2E-05", case_05),
        _case("E2E-06", case_06),
        _case("E2E-07", case_07),
        _case("E2E-08", case_08),
        _case("E2E-09", case_09),
        _case("E2E-10", case_10),
        _case("E2E-11", case_11),
        _case("E2E-12", case_12),
        _case("E2E-13", case_13),
        _case("E2E-14", case_14),
        _case("E2E-15", case_15),
    ]
    # The remaining cases need a second process or a controlled session:
    # E2E-16 (thread-local last-error) and E2E-18 (multi-process concurrency) are
    # driven by the E2E harness, E2E-17 needs a session with no keyring provider.
    _emit("E2E-16", "skip", "thread_harness")
    _emit("E2E-17", "skip", "requires_no_dbus_session")
    _emit("E2E-18", "skip", "multi_process_harness")

    for entry in created:
        try:
            ks.delete(entry)
        except ks.KylinKeystoreError:
            pass

    return 0 if all(outcomes) else 1


def _read_stdin_value() -> str:
    data = sys.stdin.buffer.read()
    text = data.decode("utf-8")
    if text.endswith("\r\n"):
        return text[:-2]
    if text.endswith("\n"):
        return text[:-1]
    return text


def _load_failure_exit(error: ks.KylinKeystoreError) -> int:
    # `op == "load"` is the wrapper's library-resolution failure; anything else
    # that reports backend_unavailable is a reachable core with no store.
    if error.code == "backend_unavailable" and error.op != "load":
        return 3
    return 2


def main(argv: list[str] | None = None) -> int:
    args = sys.argv[1:] if argv is None else argv
    if not args or args[0] in ("-h", "--help"):
        print(USAGE)
        return 0
    op = args[0]
    try:
        ks.backend_name()  # preflight: proves the core library loaded
    except ks.KylinKeystoreError as error:
        sys.stderr.write(f"kylinkeystore: {error.code}\n")
        return _load_failure_exit(error)

    try:
        if op == "--self-test":
            return self_test()
        if op == "--backend":
            print(ks.backend_name())
            return 0
        if op == "--set":
            if len(args) != 2:
                sys.stderr.write(USAGE + "\n")
                return 1
            ks.set(args[1], _read_stdin_value())
            print("ok")
            return 0
        if op == "--get":
            if len(args) != 2:
                sys.stderr.write(USAGE + "\n")
                return 1
            secret = ks.get(args[1])
            digest = hashlib.sha256(secret.expose().encode("utf-8")).hexdigest()
            print(f"size={len(secret.expose().encode('utf-8'))} sha256={digest[:16]}")
            return 0
        if op == "--delete":
            if len(args) != 2:
                sys.stderr.write(USAGE + "\n")
                return 1
            ks.delete(args[1])
            print("ok")
            return 0
        if op == "--exists":
            if len(args) != 2:
                sys.stderr.write(USAGE + "\n")
                return 1
            print("exists=true" if ks.exists(args[1]) else "exists=false")
            return 0
        sys.stderr.write(USAGE + "\n")
        return 1
    except ks.KylinKeystoreError as error:
        sys.stderr.write(f"kylinkeystore {op}: {error.code}\n")
        return 3 if error.code == "backend_unavailable" else 1
    except UnicodeDecodeError:
        sys.stderr.write("kylinkeystore --set: invalid_utf8\n")
        return 1
