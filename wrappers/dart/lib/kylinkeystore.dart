/// KylinKeystore Dart binding (`dart:ffi` over the C-ABI core).
///
/// Thin glue: load the prebuilt core library, call the C ABI declared in
/// `core/include/kylinkeystore.h`, and copy the caller-owned output buffer into
/// a Dart string. No storage logic, no rules — the Rust core is the only layer
/// that talks to the OS keystore.
///
/// Library resolution uses only app-owned bundle paths relative to the package,
/// the executable and their ancestors: `build/<platform>/<config>/{lib,bin}`,
/// `lib/`, `bin/` and `stage/core/lib`. An explicit call-site path passed to
/// `setLibraryPath` is exclusive. No module-location environment variable or
/// global system-library search path is consulted on desktop.
///
/// Secret values are returned as a redacted [Secret] whose `expose` is the
/// only reader; `toString` always renders `****`.
library;

import 'dart:convert';
import 'dart:ffi';
import 'dart:io';
import 'dart:typed_data';

import 'package:ffi/ffi.dart';

/// Stable error codes shared with every KylinKeystore wrapper.
const String codeInvalidArg = 'invalid_arg';
const String codeInvalidUtf8 = 'invalid_utf8';
const String codeNotFound = 'not_found';
const String codeBufferTooSmall = 'buffer_too_small';
const String codeBackendUnavailable = 'backend_unavailable';
const String codeAccessDenied = 'access_denied';
const String codeNotUtf8 = 'not_utf8';
const String codeOther = 'other';

/// C-ABI return codes (core/include/kylinkeystore.h).
const int _cOk = 0;
const int _cErrNullArg = 1;
const int _cErrInvalidUtf8 = 2;
const int _cErrNotFound = 3;
const int _cErrBufferTooSmall = 4;
const int _cErrBackendUnavailable = 5;
const int _cErrAccessDenied = 6;
const int _cErrNotUtf8 = 7;
const int _cErrOther = 8;

const Map<int, String> _codeNames = {
  _cErrNullArg: codeInvalidArg,
  _cErrInvalidUtf8: codeInvalidUtf8,
  _cErrNotFound: codeNotFound,
  _cErrBufferTooSmall: codeBufferTooSmall,
  _cErrBackendUnavailable: codeBackendUnavailable,
  _cErrAccessDenied: codeAccessDenied,
  _cErrNotUtf8: codeNotUtf8,
  _cErrOther: codeOther,
};

/// The get() output buffer starts here and doubles up to [_maxBytes] when the
/// core reports `KYLINKEYSTORE_ERR_BUFFER_TOO_SMALL`. No real secret is 16 MiB.
const int _initialBuffer = 1024;
const int _maxBytes = 16 << 20;

/// A wrapper-level failure with a stable, language-neutral [code].
///
/// [detail] (when present) is the core's thread-local last-error text, which
/// names the secret and the failure kind — never a secret value.
final class KylinKeystoreError implements Exception {
  final String code;
  final String op;
  final String detail;

  KylinKeystoreError(this.code, this.op, [this.detail = '']);

  @override
  String toString() =>
      'kylinkeystore $op: $code${detail.isEmpty ? '' : ': $detail'}';
}

/// A secret value read from the OS keystore.
///
/// The field is private, `toString` is masked, and the class implements no
/// `toJson`. [expose] is the only reader.
final class Secret {
  final String _value;

  const Secret._(this._value);

  /// The secret value. Never log, serialize, or print it.
  String expose() => _value;

  bool get isEmpty => _value.isEmpty;

  @override
  String toString() => '****';
}

String _libraryName() {
  if (Platform.isWindows) return 'kylinkeystore.dll';
  if (Platform.isMacOS) return 'libkylinkeystore.dylib';
  return 'libkylinkeystore.so';
}

String _join(String a, String b, [String c = '']) {
  final sep = Platform.pathSeparator;
  var out = a.endsWith(sep) ? a.substring(0, a.length - 1) : a;
  out = '$out$sep$b';
  if (c.isNotEmpty) out = '$out$sep$c';
  return out;
}

/// Best-effort package root: walk up from the running script to `pubspec.yaml`.
String? _packageRoot() {
  try {
    var dir = File(Platform.script.toFilePath()).parent;
    for (var i = 0; i < 8; i++) {
      if (File(_join(dir.path, 'pubspec.yaml')).existsSync()) return dir.path;
      final parent = dir.parent;
      if (parent.path == dir.path) break;
      dir = parent;
    }
  } catch (_) {
    // Non-file script URI (AOT snapshot) — fall back to env/system paths.
  }
  return null;
}

String? _explicitLibraryPath;

/// Set an exclusive call-site path. A wrong path never falls back.
void setLibraryPath(String path) {
  _explicitLibraryPath = path;
  _lib = null;
  _loadError = null;
}

List<String> _bundleRoots() {
  final roots = <String>[];
  void addAncestors(String start) {
    var current = Directory(start).absolute.path;
    for (var depth = 0; depth < 8; depth++) {
      if (!roots.contains(current)) roots.add(current);
      final parent = Directory(current).parent.path;
      if (parent == current) break;
      current = parent;
    }
  }

  final root = _packageRoot();
  if (root != null) addAncestors(root);
  try {
    addAncestors(File(Platform.resolvedExecutable).parent.path);
  } catch (_) {
    // A non-file executable still leaves package and cwd anchors.
  }
  addAncestors(Directory.current.path);
  return roots;
}

List<String> _candidatePaths() {
  final name = _libraryName();
  final candidates = <String>[];
  for (final root in _bundleRoots()) {
    final build = Directory(_join(root, 'build'));
    if (build.existsSync()) {
      for (final platform in build.listSync()) {
        if (platform is! Directory) continue;
        for (final config in platform.listSync()) {
          if (config is! Directory) continue;
          candidates.add(_join(_join(config.path, 'lib'), name));
          candidates.add(_join(_join(config.path, 'bin'), name));
        }
      }
    }
    candidates.add(_join(_join(root, 'lib'), name));
    candidates.add(_join(_join(root, 'bin'), name));
    candidates.add(_join(_join(_join(_join(root, 'stage'), 'core'), 'lib'), name));
  }
  return candidates.toSet().toList();
}

String _resolvePath() {
  final name = _libraryName();
  final explicit = _explicitLibraryPath;
  if (explicit != null && explicit.isNotEmpty) {
    final file = File(explicit).absolute;
    if (!file.existsSync()) {
      throw KylinKeystoreError(
        codeBackendUnavailable, 'load',
        'native module kylinkeystore-core ($name) not found at explicit path '
        '${file.path}; no fallback is attempted');
    }
    return file.path;
  }
  final searched = _candidatePaths();
  for (final candidate in searched) {
    if (File(candidate).existsSync()) return candidate;
  }
  throw KylinKeystoreError(
    codeBackendUnavailable, 'load',
    'native module kylinkeystore-core ($name) is missing from the app-owned bundle. '
    'Stage it with a build or pass an explicit path to setLibraryPath; no '
    'environment or global system-library fallback is attempted. '
    'Searched: ${searched.join(', ')}');
}

DynamicLibrary? _lib;
String? _loadError;

DynamicLibrary _require() {
  final local = _lib;
  if (local != null) return local;
  if (_loadError == null) {
    try {
      if (Platform.isIOS) {
        // The iOS slice is a static library linked into the Runner binary; the
        // Dart FFI symbols resolve from the process image (no dlopen in an app).
        _lib = DynamicLibrary.process();
      } else if (Platform.isAndroid) {
        // Package-provided native library directory (standard Android loader).
        _lib = DynamicLibrary.open('libkylinkeystore.so');
      } else {
        _lib = DynamicLibrary.open(_resolvePath());
      }
      return _lib!;
    } catch (exc) {
      _loadError = 'load kylinkeystore-core: $exc';
    }
  }
  throw KylinKeystoreError(codeBackendUnavailable, 'load', _loadError ?? '');
}

/// Reject an argument the C ABI cannot carry: an embedded NUL byte (the ABI is
/// NUL-terminated) or a lone surrogate (not encodable as UTF-8; Dart's encoder
/// would silently replace it with U+FFFD and corrupt the stored value).
void _guard(String text, String op) {
  for (var i = 0; i < text.codeUnits.length; i++) {
    final unit = text.codeUnits[i];
    if (unit >= 0xd800 && unit <= 0xdbff) {
      final next = i + 1 < text.codeUnits.length ? text.codeUnits[i + 1] : 0;
      if (next >= 0xdc00 && next <= 0xdfff) {
        i++;
        continue;
      }
      throw KylinKeystoreError(codeInvalidUtf8, op, 'lone surrogate');
    }
    if (unit >= 0xdc00 && unit <= 0xdfff) {
      throw KylinKeystoreError(codeInvalidUtf8, op, 'lone surrogate');
    }
  }
  if (text.contains('\u0000')) {
    throw KylinKeystoreError(codeInvalidArg, op, 'embedded NUL byte');
  }
}

/// Decode a NUL-terminated byte buffer into a Dart string.
String _decodeZ(Uint8List bytes) {
  final end = bytes.indexOf(0);
  return utf8.decode(bytes.sublist(0, end < 0 ? bytes.length : end),
      allowMalformed: true);
}

String _lastError() {
  final lib = _lib;
  if (lib == null) return '';
  final fn = lib
      .lookup<
          NativeFunction<
              Int32 Function(Pointer<Uint8>, Uint64)>>('kylinkeystore_last_error')
      .asFunction<int Function(Pointer<Uint8>, int)>();
  final buf = malloc<Uint8>(512);
  try {
    if (fn(buf, 512) != _cOk) return '';
    return _decodeZ(buf.asTypedList(512));
  } finally {
    malloc.free(buf);
  }
}

KylinKeystoreError _error(String op, int code) =>
    KylinKeystoreError(_codeNames[code] ?? codeOther, op, _lastError());

/// Store (or overwrite) [value] under [name].
void set(String name, String value) {
  _guard(name, 'set');
  _guard(value, 'set');
  final lib = _require();
  final fn = lib
      .lookup<
          NativeFunction<
              Int32 Function(
                  Pointer<Uint8>, Pointer<Uint8>)>>('kylinkeystore_set')
      .asFunction<int Function(Pointer<Uint8>, Pointer<Uint8>)>();
  final nameBytes = utf8.encode(name);
  final valueBytes = utf8.encode(value);
  final cName = malloc<Uint8>(nameBytes.length + 1);
  final cValue = malloc<Uint8>(valueBytes.length + 1);
  try {
    cName.asTypedList(nameBytes.length + 1)
      ..setAll(0, nameBytes)
      ..[nameBytes.length] = 0;
    cValue.asTypedList(valueBytes.length + 1)
      ..setAll(0, valueBytes)
      ..[valueBytes.length] = 0;
    final code = fn(cName, cValue);
    if (code != _cOk) throw _error('set', code);
  } finally {
    // Wipe before freeing: these buffers held name and value bytes.
    final nameLen = nameBytes.length + 1;
    final valueLen = valueBytes.length + 1;
    cName.asTypedList(nameLen).fillRange(0, nameLen, 0);
    cValue.asTypedList(valueLen).fillRange(0, valueLen, 0);
    malloc.free(cName);
    malloc.free(cValue);
  }
}

/// Read the secret stored under [name].
///
/// Throws [KylinKeystoreError] with `code == codeNotFound` when the entry does
/// not exist.
Secret get(String name) {
  _guard(name, 'get');
  final lib = _require();
  final fn = lib
      .lookup<
          NativeFunction<
              Int32 Function(Pointer<Uint8>, Pointer<Uint8>, Uint64,
                  Pointer<Uint64>)>>('kylinkeystore_get')
      .asFunction<
          int Function(Pointer<Uint8>, Pointer<Uint8>, int, Pointer<Uint64>)>();
  final cName = name.toNativeUtf8().cast<Uint8>();
  try {
    var cap = _initialBuffer;
    while (true) {
      // calloc zero-fills, so a short read can never leak stale bytes.
      final buf = calloc<Uint8>(cap);
      final outLen = calloc<Uint64>();
      try {
        final code = fn(cName, buf, cap, outLen);
        if (code == _cOk) {
          return Secret._(utf8.decode(buf.asTypedList(outLen.value)));
        }
        if (code != _cErrBufferTooSmall || cap >= _maxBytes) {
          throw _error('get', code);
        }
      } finally {
        // Wipe before freeing: the core may have written value bytes.
        buf.asTypedList(cap).fillRange(0, cap, 0);
        malloc.free(buf);
        malloc.free(outLen);
      }
      cap = cap * 2 > _maxBytes ? _maxBytes : cap * 2;
    }
  } finally {
    malloc.free(cName);
  }
}

/// Delete the secret stored under [name]. A missing entry is not an error.
void delete(String name) {
  _guard(name, 'delete');
  final lib = _require();
  final fn = lib
      .lookup<NativeFunction<Int32 Function(Pointer<Uint8>)>>(
          'kylinkeystore_delete')
      .asFunction<int Function(Pointer<Uint8>)>();
  final cName = name.toNativeUtf8().cast<Uint8>();
  try {
    final code = fn(cName);
    if (code != _cOk) throw _error('delete', code);
  } finally {
    malloc.free(cName);
  }
}

/// Whether [name] is stored in the keystore.
bool exists(String name) {
  _guard(name, 'exists');
  final lib = _require();
  final fn = lib
      .lookup<NativeFunction<Int32 Function(Pointer<Uint8>)>>(
          'kylinkeystore_exists')
      .asFunction<int Function(Pointer<Uint8>)>();
  final cName = name.toNativeUtf8().cast<Uint8>();
  try {
    final result = fn(cName);
    if (result == 1) return true;
    if (result == 0) return false;
    // The core returns a NEGATED error code for keystore failures.
    throw _error('exists', -result);
  } finally {
    malloc.free(cName);
  }
}

/// The backend identifier, e.g. `"os-keystore"`.
String backendName() {
  final lib = _require();
  final fn = lib
      .lookup<
          NativeFunction<
              Int32 Function(
                  Pointer<Uint8>, Uint64)>>('kylinkeystore_backend_name')
      .asFunction<int Function(Pointer<Uint8>, int)>();
  var cap = 64;
  while (true) {
    final buf = calloc<Uint8>(cap);
    try {
      final code = fn(buf, cap);
      if (code == _cOk) return _decodeZ(buf.asTypedList(cap));
      if (code != _cErrBufferTooSmall || cap >= _maxBytes) {
        throw _error('backend_name', code);
      }
    } finally {
      malloc.free(buf);
    }
    cap *= 2;
  }
}
