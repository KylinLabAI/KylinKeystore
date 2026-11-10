"""Canonical JSON encoding shared by every test suite.

The E2E conformance gate compares the ``results`` array only: environment
metadata (host, runner, device, resolved paths) lives in a separate report and
must never enter the compared payload. Encoding is deterministic so two apps
that agree semantically produce byte-identical bytes.
"""

import json


def canonical_bytes(value):
    """Return the UTF-8 canonical encoding of ``value``."""
    return json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def write_canonical(path, value):
    """Write ``value`` to ``path`` as canonical JSON plus one trailing newline."""
    data = canonical_bytes(value) + b"\n"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return data


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))
