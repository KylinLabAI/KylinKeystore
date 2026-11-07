#!/usr/bin/env python3
"""sampleWinPythonTest — thin CLI client for the KylinKeystore Python wrapper.

The sample is glue only: it parses argv, reads a value from stdin, and calls the
public functions of ``wrappers/python/kylinkeystore``. It contains no keystore
logic, no retries, and no storage of its own.

The secret value never appears on argv and never reaches stdout/stderr:
  --set <name>      value from stdin
  --get <name>      prints  len=<n> sha256=<first 16 hex chars>
  --exists <name>   prints  1 or 0
  --delete <name>   prints  ok
  --backend         prints  the wrapper's backend name
  --self-test       runs the shared in-process case subset

Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
3 backend unavailable.
"""

from __future__ import annotations

import hashlib
import os
import sys
import threading
from pathlib import Path

USAGE = (
    "usage: main.py --self-test | --backend | --set <name> | --get <name> | "
    "--delete <name> | --exists <name>\n"
    "  the value for --set is read from stdin (never from argv)"
)

SAMPLE = "sampleWinPythonTest"


def _wrapper_path() -> Path:
    # examples/samples/<sample>/ -> repo root
    return Path(__file__).resolve().parents[3] / "wrappers" / "python"


sys.path.insert(0, str(_wrapper_path()))
import kylinkeystore as ks  # noqa: E402  (path is set up first on purpose)


def usage_error(detail: str) -> int:
    sys.stderr.write(f"usage error: {detail}\n{USAGE}\n")
    return 1


def read_stdin_value() -> str:
    # Decode explicitly as UTF-8 so the Windows console's legacy codepage
    # cannot mangle a secret value.
    value = sys.stdin.buffer.read().decode("utf-8")
    if value.endswith("\n"):
        value = value[:-1]
    if value.endswith("\r"):
        value = value[:-1]
    return value


def digest_prefix(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()[:16]


def exit_code_for(error: ks.KylinKeystoreError) -> int:
    if error.code == ks.BACKEND_UNAVAILABLE:
        return 2 if error.op == "load" else 3
    return 1


class CaseFail(Exception):
    """An assertion inside a case. The message is the reason token."""


def expect(condition: bool, reason: str) -> None:
    if not condition:
        raise CaseFail(reason)


class SelfTest:
    def __init__(self) -> None:
        self.namespace = f"kylinkeystore.sample.{SAMPLE}.{os.getpid()}"
        self.names: list[str] = []
        self.lines: list[str] = []
        self.any_fail = False
        self.load_failed = False
        self.backend_unavailable = False

    # -- plumbing ---------------------------------------------------------
    def name(self, suffix: str) -> str:
        full = f"{self.namespace}.{suffix}"
        self.names.append(full)
        return full

    def run_case(self, case_id: str, body) -> None:
        try:
            result, reason = body()
        except CaseFail as failure:
            result, reason = "fail", str(failure)
        except ks.KylinKeystoreError as error:
            if error.code == ks.BACKEND_UNAVAILABLE:
                if error.op == "load":
                    self.load_failed = True
                else:
                    self.backend_unavailable = True
            result, reason = "fail", error.code
        except Exception:  # noqa: BLE001 - any other failure is a case failure
            result, reason = "fail", "exception"
        if result == "fail":
            self.any_fail = True
        self.lines.append(f"case={case_id} result={result} reason={reason}")

    def run(self) -> int:
        self.run_case("E2E-01", self.case_load)
        self.run_case("E2E-02", self.case_backend_identity)
        self.run_case("E2E-03", self.case_round_trip)
        self.run_case("E2E-04", self.case_overwrite)
        self.run_case("E2E-05", self.case_missing_get)
        self.run_case("E2E-06", self.case_delete_idempotent)
        self.run_case("E2E-07", self.case_exists_semantics)
        self.run_case("E2E-08", self.case_empty_value)
        self.run_case("E2E-09", self.case_unicode)
        self.run_case("E2E-10", self.case_long_value)
        self.lines.append("case=E2E-13 result=skip reason=cross_process")
        self.run_case("E2E-14", self.case_masking)
        self.run_case("E2E-15", self.case_error_text)
        self.run_case("E2E-16", self.case_thread_isolation)
        self.lines.append("case=E2E-17 result=skip reason=requires_no_backend_host")
        self.lines.append("case=E2E-18 result=skip reason=cross_process")

        self.cleanup()
        for line in self.lines:
            print(line)
        if self.load_failed:
            return 2
        if self.backend_unavailable:
            return 3
        return 1 if self.any_fail else 0

    def cleanup(self) -> None:
        for name in self.names:
            try:
                ks.delete(name)
            except ks.KylinKeystoreError:
                pass  # best effort: a load failure makes cleanup impossible

    # -- cases ------------------------------------------------------------
    def case_load(self):
        expect(ks.backend_name() == "os-keystore", "unexpected_backend")
        return "pass", "ok"

    def case_backend_identity(self):
        expect(ks.backend_name() == "os-keystore", "unexpected_backend")
        return "pass", "ok"

    def case_round_trip(self):
        name = self.name("e2e03")
        ks.delete(name)
        expect(not ks.exists(name), "exists_after_delete")
        value = "correct horse battery staple"
        ks.set(name, value)
        expect(ks.get(name).expose() == value, "value_mismatch")
        expect(ks.exists(name), "exists_after_set")
        ks.delete(name)
        expect(not ks.exists(name), "exists_after_second_delete")
        return "pass", "ok"

    def case_overwrite(self):
        name = self.name("e2e04")
        ks.delete(name)
        ks.set(name, "first-value")
        ks.set(name, "second-value")
        expect(ks.get(name).expose() == "second-value", "not_overwritten")
        expect(ks.exists(name), "exists_after_overwrite")
        ks.delete(name)
        return "pass", "ok"

    def case_missing_get(self):
        name = self.name("e2e05")
        ks.delete(name)
        try:
            ks.get(name)
        except ks.KylinKeystoreError as error:
            expect(error.code == ks.NOT_FOUND, "expected_not_found")
        else:
            raise CaseFail("expected_not_found")
        # The process must stay usable: a following operation succeeds.
        expect(not ks.exists(self.name("e2e05.absent")), "unexpected_exists")
        return "pass", "ok"

    def case_delete_idempotent(self):
        name = self.name("e2e06")
        ks.delete(name)
        ks.delete(name)
        expect(not ks.exists(name), "exists_after_delete")
        return "pass", "ok"

    def case_exists_semantics(self):
        present = self.name("e2e07.present")
        absent = self.name("e2e07.absent")
        ks.delete(absent)
        ks.set(present, "present")
        expect(ks.exists(present), "expected_1")
        expect(not ks.exists(absent), "expected_0")
        ks.delete(present)
        return "pass", "ok"

    def case_empty_value(self):
        name = self.name("e2e08")
        ks.delete(name)
        ks.set(name, "")
        expect(ks.get(name).is_empty(), "expected_empty")
        expect(ks.exists(name), "exists_after_empty_set")
        ks.delete(name)
        return "pass", "ok"

    def case_unicode(self):
        name = self.name("e2e09")
        value = "密钥-🔑-café-ß-日本語"
        ks.delete(name)
        ks.set(name, value)
        same = ks.get(name).expose() == value
        ks.delete(name)
        expect(same, "value_mismatch")
        return "pass", "ok"

    def case_long_value(self):
        name = self.name("e2e10")
        value = "k" * 1200
        ks.delete(name)
        ks.set(name, value)
        same = ks.get(name).expose() == value
        ks.delete(name)
        expect(same, "value_mismatch")
        return "pass", "ok"

    def case_masking(self):
        name = self.name("e2e14")
        value = "masking-sentinel-value"
        try:
            ks.delete(name)
            ks.set(name, value)
        except ks.KylinKeystoreError:
            return "skip", "requires_backend"
        secret = ks.get(name)
        rendered = (str(secret), repr(secret), f"{secret}")
        ks.delete(name)
        for text in rendered:
            expect("****" in text, "mask_missing")
            expect(value not in text, "value_in_render")
            expect(text != value, "value_in_render")
        expect(secret.expose() == value, "expose_mismatch")
        try:
            import json

            json.dumps(secret)
        except TypeError:
            return "pass", "masked_renderings"
        raise CaseFail("serialization_surface")

    def case_error_text(self):
        sentinel = f"SENTINEL-{os.getpid()}-DO-NOT-LEAK"
        # invalid_arg: rejected by the wrapper guard before the keystore is
        # touched; the message must not echo the value.
        try:
            ks.set("e2e15\0name", sentinel)
        except ks.KylinKeystoreError as error:
            expect(error.code == ks.INVALID_ARG, "wrong_code")
            expect(sentinel not in str(error), "sentinel_leaked")
        else:
            raise CaseFail("expected_invalid_arg")
        # not_found: the detail text names the secret, never its value.
        absent = self.name("e2e15.absent")
        ks.delete(absent)
        try:
            ks.get(absent)
        except ks.KylinKeystoreError as error:
            expect(sentinel not in str(error), "sentinel_leaked")
            expect(sentinel not in error.detail, "sentinel_leaked")
        else:
            raise CaseFail("expected_not_found")
        return "pass", "ok"

    def case_thread_isolation(self):
        alpha = self.name("e2e16.alpha")
        beta = self.name("e2e16.beta")
        ks.delete(alpha)
        ks.delete(beta)
        details: dict[str, str] = {}
        lock = threading.Lock()

        def worker(key: str, name: str) -> None:
            try:
                ks.get(name)
                detail = "no_error"
            except ks.KylinKeystoreError as error:
                detail = error.detail
            with lock:
                details[key] = detail

        threads = [
            threading.Thread(target=worker, args=("alpha", alpha)),
            threading.Thread(target=worker, args=("beta", beta)),
        ]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        expect("alpha" in details.get("alpha", ""), "missing_alpha_detail")
        expect("beta" in details.get("beta", ""), "missing_beta_detail")
        expect("beta" not in details.get("alpha", ""), "cross_thread_contamination")
        expect("alpha" not in details.get("beta", ""), "cross_thread_contamination")
        return "pass", "ok"


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        return usage_error("missing command")
    command = argv[1]

    if command == "--self-test":
        if len(argv) != 2:
            return usage_error("--self-test takes no arguments")
        return SelfTest().run()

    if command == "--backend":
        if len(argv) != 2:
            return usage_error("--backend takes no arguments")
        try:
            print(ks.backend_name())
            return 0
        except ks.KylinKeystoreError as error:
            sys.stderr.write(f"error: {error.code} (op={error.op})\n")
            return exit_code_for(error)

    if command in ("--set", "--get", "--delete", "--exists"):
        if len(argv) != 3:
            return usage_error(f"{command} takes exactly one name argument")
        name = argv[2]
        try:
            if command == "--set":
                ks.set(name, read_stdin_value())
                print("ok")
                return 0
            if command == "--get":
                value = ks.get(name).expose()
                print(f"len={len(value.encode('utf-8'))} sha256={digest_prefix(value)}")
                return 0
            if command == "--delete":
                ks.delete(name)
                print("ok")
                return 0
            print("1" if ks.exists(name) else "0")
            return 0
        except ks.KylinKeystoreError as error:
            sys.stderr.write(f"error: {error.code} (op={error.op})\n")
            return exit_code_for(error)

    return usage_error(f"unknown command: {command}")


if __name__ == "__main__":
    sys.exit(main(sys.argv))
