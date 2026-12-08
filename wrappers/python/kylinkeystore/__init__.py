"""KylinKeystore Python binding (ctypes over the C-ABI core).

This package is THIN: it loads the prebuilt core library, calls the C ABI
declared in ``core/include/kylinkeystore.h``, and copies the caller-owned
output buffer into a Python string. No storage logic, no rules, no computation
— the Rust core is the only layer that talks to the OS keystore.

Library resolution:

1. An explicit call-site path passed to :func:`set_library_path` (exclusive).
2. App-owned bundle paths relative to this package, the executable and their
   ancestors: ``build/<platform>/<config>/{lib,bin}``, ``lib/``, ``bin/`` and
   ``stage/core/lib``.

No module-location environment variable, bare library name or global system
search path is consulted. A missing module fails closed with the searched paths.

Secret values are returned as a redacted :class:`Secret` whose ``expose`` is
the only reader; ``str`` / ``repr`` always render ``****``.
"""

from __future__ import annotations

import ctypes
import platform
import sys
from pathlib import Path

__all__ = [
    "KylinKeystoreError",
    "Secret",
    "set_library_path",
    "backend_name",
    "delete",
    "exists",
    "get",
    "set",
]

# Stable error codes shared with every KylinKeystore wrapper.
INVALID_ARG = "invalid_arg"
INVALID_UTF8 = "invalid_utf8"
NOT_FOUND = "not_found"
BUFFER_TOO_SMALL = "buffer_too_small"
BACKEND_UNAVAILABLE = "backend_unavailable"
ACCESS_DENIED = "access_denied"
NOT_UTF8 = "not_utf8"
OTHER = "other"

# C-ABI return codes (core/include/kylinkeystore.h).
_C_OK = 0
_C_ERR_NULL_ARG = 1
_C_ERR_INVALID_UTF8 = 2
_C_ERR_NOT_FOUND = 3
_C_ERR_BUFFER_TOO_SMALL = 4
_C_ERR_BACKEND_UNAVAILABLE = 5
_C_ERR_ACCESS_DENIED = 6
_C_ERR_NOT_UTF8 = 7
_C_ERR_OTHER = 8

_CODE_NAMES = {
    _C_ERR_NULL_ARG: INVALID_ARG,
    _C_ERR_INVALID_UTF8: INVALID_UTF8,
    _C_ERR_NOT_FOUND: NOT_FOUND,
    _C_ERR_BUFFER_TOO_SMALL: BUFFER_TOO_SMALL,
    _C_ERR_BACKEND_UNAVAILABLE: BACKEND_UNAVAILABLE,
    _C_ERR_ACCESS_DENIED: ACCESS_DENIED,
    _C_ERR_NOT_UTF8: NOT_UTF8,
    _C_ERR_OTHER: OTHER,
}

# The get() output buffer starts here and doubles up to _MAX_BYTES when the
# core reports KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL. No real secret is 16 MiB.
_INITIAL_BUFFER = 1024
_MAX_BYTES = 16 << 20

_LIB: ctypes.CDLL | None = None
_LOAD_ERROR: str | None = None


class KylinKeystoreError(RuntimeError):
    """A wrapper-level failure with a stable, language-neutral ``code``.

    ``detail`` (when present) is the core's thread-local last-error text, which
    names the secret and the failure kind — never a secret value.
    """

    def __init__(self, code: str, op: str, detail: str = ""):
        self.code = code
        self.op = op
        self.detail = detail
        message = f"kylinkeystore {op}: {code}"
        if detail:
            message += f": {detail}"
        super().__init__(message)


class Secret:
    """A secret value read from the OS keystore.

    The value is slot-private, ``str``/``repr`` render ``****``, and the object
    exposes no serialization surface. ``expose`` is the only reader.
    """

    __slots__ = ("_value",)

    def __init__(self, value: str):
        self._value = value

    def expose(self) -> str:
        """Return the secret value. Never log, serialize, or print it."""
        return self._value

    def is_empty(self) -> bool:
        return self._value == ""

    def __str__(self) -> str:
        return "****"

    def __repr__(self) -> str:
        return "Secret(****)"


_EXPLICIT_LIBRARY: str | None = None


def set_library_path(path: str | Path) -> None:
    """Set an exclusive call-site path. A wrong path never falls back."""
    global _EXPLICIT_LIBRARY, _LIB, _LOAD_ERROR
    _EXPLICIT_LIBRARY = str(path)
    _LIB = None
    _LOAD_ERROR = None


def _library_name() -> str:
    system = platform.system().lower()
    if system == "windows":
        return "kylinkeystore.dll"
    if system == "darwin":
        return "libkylinkeystore.dylib"
    return "libkylinkeystore.so"


def _bundle_roots() -> list[Path]:
    anchors = [Path(__file__).resolve().parent]
    try:
        anchors.append(Path(sys.executable).resolve().parent)
    except OSError:
        pass
    roots: list[Path] = []
    for anchor in anchors:
        current = anchor
        for _ in range(8):
            if current not in roots:
                roots.append(current)
            parent = current.parent
            if parent == current:
                break
            current = parent
    return roots


def _candidate_paths() -> list[Path]:
    name = _library_name()
    candidates: list[Path] = []
    for root in _bundle_roots():
        build = root / "build"
        if build.is_dir():
            for platform_dir in sorted(build.iterdir()):
                if not platform_dir.is_dir():
                    continue
                for config_dir in sorted(platform_dir.iterdir()):
                    if not config_dir.is_dir():
                        continue
                    for sub in ("lib", "bin"):
                        candidates.append(config_dir / sub / name)
        for sub in ("lib", "bin", "stage/core/lib"):
            candidates.append(root / sub / name)
    unique: list[Path] = []
    for candidate in candidates:
        if candidate not in unique:
            unique.append(candidate)
    return unique


def _resolve_path() -> str:
    name = _library_name()
    if _EXPLICIT_LIBRARY is not None:
        candidate = Path(_EXPLICIT_LIBRARY).resolve()
        if not candidate.is_file():
            raise KylinKeystoreError(
                BACKEND_UNAVAILABLE, "load",
                f"native module kylinkeystore-core ({name}) not found at explicit "
                f"path {candidate}; no fallback is attempted")
        return str(candidate)
    searched = _candidate_paths()
    for candidate in searched:
        if candidate.is_file():
            return str(candidate.resolve())
    raise KylinKeystoreError(
        BACKEND_UNAVAILABLE, "load",
        "native module kylinkeystore-core (%s) is missing from the app-owned bundle. "
        "Stage it with 'python scripts/build.py build' or pass an explicit path to "
        "set_library_path; no environment or global system-library fallback is "
        "attempted. Searched: %s" % (name, ", ".join(str(p) for p in searched)))


def _load() -> ctypes.CDLL:
    """Load the shared library once per process.

    A load failure is reported by every API call as ``backend_unavailable``
    rather than failing at import.
    """
    global _LIB, _LOAD_ERROR
    if _LIB is not None:
        return _LIB
    if _LOAD_ERROR is None:
        path = ""
        try:
            path = _resolve_path()
            lib = ctypes.CDLL(path)
            lib.kylinkeystore_set.argtypes = [ctypes.c_char_p, ctypes.c_char_p]
            lib.kylinkeystore_set.restype = ctypes.c_int
            lib.kylinkeystore_get.argtypes = [
                ctypes.c_char_p,
                ctypes.c_char_p,
                ctypes.c_size_t,
                ctypes.POINTER(ctypes.c_size_t),
            ]
            lib.kylinkeystore_get.restype = ctypes.c_int
            lib.kylinkeystore_delete.argtypes = [ctypes.c_char_p]
            lib.kylinkeystore_delete.restype = ctypes.c_int
            lib.kylinkeystore_exists.argtypes = [ctypes.c_char_p]
            lib.kylinkeystore_exists.restype = ctypes.c_int
            lib.kylinkeystore_backend_name.argtypes = [
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.kylinkeystore_backend_name.restype = ctypes.c_int
            lib.kylinkeystore_last_error.argtypes = [
                ctypes.c_char_p,
                ctypes.c_size_t,
            ]
            lib.kylinkeystore_last_error.restype = ctypes.c_int
            _LIB = lib
        except OSError as exc:
            _LOAD_ERROR = f"load {path}: {exc}"
        except KylinKeystoreError as exc:
            _LOAD_ERROR = exc.detail
    if _LIB is None:
        raise KylinKeystoreError(
            BACKEND_UNAVAILABLE, "load", _LOAD_ERROR or "")
    return _LIB


def _encode(text: str, op: str) -> bytes:
    """Encode an argument the C ABI can carry.

    The C ABI cannot represent an embedded NUL, and a lone surrogate cannot be
    encoded as UTF-8 — both are rejected before the keystore is touched, with
    the same codes every other wrapper uses.
    """
    try:
        encoded = text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise KylinKeystoreError(INVALID_UTF8, op, str(exc)) from exc
    if b"\x00" in encoded:
        raise KylinKeystoreError(INVALID_ARG, op, "embedded NUL byte")
    return encoded


def _last_error(lib: ctypes.CDLL) -> str:
    """Fetch the thread-local detail text (same thread as the failed call)."""
    buf = ctypes.create_string_buffer(512)
    if lib.kylinkeystore_last_error(buf, len(buf)) != _C_OK:
        return ""
    return buf.value.decode("utf-8", errors="replace")


def _error(op: str, code: int) -> KylinKeystoreError:
    name = _CODE_NAMES.get(code, OTHER)
    lib = _LIB
    detail = _last_error(lib) if lib is not None else ""
    return KylinKeystoreError(name, op, detail)


def set(name: str, value: str) -> None:
    """Store (or overwrite) ``value`` under ``name``."""
    encoded_name = _encode(name, "set")
    encoded_value = _encode(value, "set")
    lib = _load()
    code = lib.kylinkeystore_set(encoded_name, encoded_value)
    if code != _C_OK:
        raise _error("set", code)


def get(name: str) -> Secret:
    """Read the secret stored under ``name``.

    Raises :class:`KylinKeystoreError` with ``code == "not_found"`` when the
    entry does not exist.
    """
    encoded_name = _encode(name, "get")
    lib = _load()
    buf = ctypes.create_string_buffer(_INITIAL_BUFFER)
    length = ctypes.c_size_t(0)
    while True:
        code = lib.kylinkeystore_get(
            encoded_name, buf, len(buf), ctypes.byref(length))
        if code == _C_OK:
            value = buf.raw[: length.value].decode("utf-8")
            ctypes.memset(buf, 0, len(buf))
            return Secret(value)
        if code != _C_ERR_BUFFER_TOO_SMALL or len(buf) >= _MAX_BYTES:
            ctypes.memset(buf, 0, len(buf))
            raise _error("get", code)
        ctypes.memset(buf, 0, len(buf))
        buf = ctypes.create_string_buffer(min(len(buf) * 2, _MAX_BYTES))


def delete(name: str) -> None:
    """Delete the secret stored under ``name``. A missing entry is not an error."""
    encoded_name = _encode(name, "delete")
    lib = _load()
    code = lib.kylinkeystore_delete(encoded_name)
    if code != _C_OK:
        raise _error("delete", code)


def exists(name: str) -> bool:
    """Return whether ``name`` is stored in the keystore."""
    encoded_name = _encode(name, "exists")
    lib = _load()
    result = lib.kylinkeystore_exists(encoded_name)
    if result == 1:
        return True
    if result == 0:
        return False
    # The core returns a NEGATED error code for keystore failures.
    raise _error("exists", -result)


def backend_name() -> str:
    """Return the backend identifier, e.g. ``"os-keystore"``."""
    lib = _load()
    buf = ctypes.create_string_buffer(64)
    while True:
        code = lib.kylinkeystore_backend_name(buf, len(buf))
        if code == _C_OK:
            value = buf.value.decode("utf-8")
            ctypes.memset(buf, 0, len(buf))
            return value
        if code != _C_ERR_BUFFER_TOO_SMALL or len(buf) >= _MAX_BYTES:
            ctypes.memset(buf, 0, len(buf))
            raise _error("backend_name", code)
        ctypes.memset(buf, 0, len(buf))
        buf = ctypes.create_string_buffer(min(len(buf) * 2, _MAX_BYTES))
