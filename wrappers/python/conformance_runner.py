"""JSON-lines conformance runner for the Python wrapper.

``test/runners/conformance.py`` starts this process once and sends one JSON
request per line; each request is answered with exactly one JSON response line:

    {"op":"set","name":"...","value":"..."}   -> {"ok":true}
    {"op":"get","name":"..."}                 -> {"ok":true,"value":"..."}
    {"op":"delete","name":"..."}              -> {"ok":true}
    {"op":"exists","name":"..."}              -> {"ok":true,"exists":true}
    {"op":"backend"}                          -> {"ok":true,"backend":"os-keystore"}
    failure                                   -> {"ok":false,"error":"<code>","message":"..."}

Values travel only over this pipe; the orchestrator compares them by bytes and
never prints them.
"""

from __future__ import annotations

import json
import sys

# Running this file as a script puts wrappers/python/ on sys.path[0], which is
# where the kylinkeystore package lives.
import kylinkeystore as ks  # noqa: E402


def error_response(exc: Exception) -> dict:
    if isinstance(exc, ks.KylinKeystoreError):
        return {"ok": False, "error": exc.code, "message": str(exc)}
    return {"ok": False, "error": ks.OTHER, "message": f"{type(exc).__name__}: {exc}"}


def handle(request: dict) -> dict:
    op = request.get("op", "")
    name = request.get("name", "")
    try:
        if op == "set":
            ks.set(name, request.get("value", ""))
            return {"ok": True}
        if op == "get":
            secret = ks.get(name)
            return {"ok": True, "value": secret.expose()}
        if op == "delete":
            ks.delete(name)
            return {"ok": True}
        if op == "exists":
            return {"ok": True, "exists": ks.exists(name)}
        if op == "backend":
            return {"ok": True, "backend": ks.backend_name()}
    except Exception as exc:  # noqa: BLE001 - reported as a structured failure
        return error_response(exc)
    return {"ok": False, "error": ks.INVALID_ARG, "message": f"unknown op: {op}"}


def main() -> int:
    # Piped stdio on Windows defaults to the ANSI codepage (e.g. GBK), which
    # mangles non-ASCII values; the RPC is UTF-8 by contract.
    sys.stdin.reconfigure(encoding="utf-8")
    sys.stdout.reconfigure(encoding="utf-8")
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {
                "ok": False,
                "error": ks.INVALID_ARG,
                "message": f"invalid request: {exc}",
            }
        else:
            response = handle(request)
        sys.stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
