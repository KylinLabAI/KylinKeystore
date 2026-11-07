// KylinKeystore desktop sample — CLI + in-process self-test (Dart).
//
// Used by `sampleMacDartTest` (and the mobile Dart samples in a later phase).
//
// CLI contract (plan §3.1/§3.2): `--self-test`, `--backend`, `--set <name>`
// (value on stdin), `--get <name>` (size + SHA-256 only), `--delete <name>`,
// `--exists <name>`. Exit codes: 0 pass, 1 assertion/operation failure,
// 2 core library not loadable, 3 backend unavailable.
//
// Build input: the packaged core slice + the Dart wrapper source
// (`wrappers/dart`), never the repo's `core/src`.

import 'dart:convert';
import 'dart:io';
import 'dart:math' as math;

import 'package:kylinkeystore/kylinkeystore.dart' as ks;

const String _mask = '****';
const String _sentinel = 'sentinel-do-not-print-7f3a';
final String _longValue = 'k' * 1200;
const String _unicodeValue = '密钥-🔑-café-ß-日本語';
const String _usage = 'usage: sample --self-test | --backend | --set <name> (value on stdin) | '
    '--get <name> | --delete <name> | --exists <name>';

/// A case this single-process CLI cannot run; [reason] names its owner.
class _Skip implements Exception {
  _Skip(this.reason);
  final String reason;
}

/// A failed sample assertion.
class _Assertion implements Exception {
  _Assertion(this.reason);
  final String reason;
}

void _emit(String caseId, String result, String reason) {
  stdout.writeln('case=$caseId result=$result reason=$reason');
}

void _check(bool condition, String reason) {
  if (!condition) throw _Assertion(reason);
}

bool _runCase(String caseId, void Function() body) {
  try {
    body();
  } on _Skip catch (skip) {
    _emit(caseId, 'skip', skip.reason);
    return true;
  } on _Assertion catch (failure) {
    _emit(caseId, 'fail', failure.reason);
    return false;
  } on ks.KylinKeystoreError catch (error) {
    _emit(caseId, 'fail', error.code);
    return false;
  } catch (_) {
    _emit(caseId, 'fail', 'unexpected_error');
    return false;
  }
  _emit(caseId, 'pass', 'ok');
  return true;
}

String _randomSuffix() {
  final random = math.Random.secure();
  return List<String>.generate(4, (_) => random.nextInt(0x10000).toRadixString(16).padLeft(4, '0')).join();
}

String _readStdinValue() {
  final line = stdin.readLineSync();
  if (line == null) return '';
  return line.endsWith('\r') ? line.substring(0, line.length - 1) : line;
}

String _sha256Prefix(String value) {
  final digest = _Sha256().digest(utf8.encode(value));
  return _hex(digest).substring(0, 16);
}

String _hex(List<int> bytes) {
  final buffer = StringBuffer();
  for (final byte in bytes) {
    buffer.write(byte.toRadixString(16).padLeft(2, '0'));
  }
  return buffer.toString();
}

int _selfTest() {
  final namespace = 'kylinkeystore-sample-dart-${_randomSuffix()}';
  final created = <String>[];
  final outcomes = <bool>[];

  String name(String suffix) {
    final full = '$namespace.$suffix';
    created.add(full);
    return full;
  }

  outcomes.add(_runCase('E2E-01', () {
    _check(ks.backendName().isNotEmpty, 'backend name is empty');
  }));
  outcomes.add(_runCase('E2E-02', () {
    _check(ks.backendName() == 'os-keystore', 'unexpected backend');
  }));
  outcomes.add(_runCase('E2E-03', () {
    final entry = name('round-trip');
    ks.delete(entry);
    _check(!ks.exists(entry), 'entry must not exist before set');
    ks.set(entry, 'correct horse battery staple');
    _check(ks.exists(entry), 'entry must exist after set');
    _check(ks.get(entry).expose() == 'correct horse battery staple', 'round trip value mismatch');
    ks.delete(entry);
    _check(!ks.exists(entry), 'entry must be gone after delete');
  }));
  outcomes.add(_runCase('E2E-04', () {
    final entry = name('overwrite');
    ks.set(entry, 'first');
    ks.set(entry, 'second');
    _check(ks.get(entry).expose() == 'second', 'overwrite did not take effect');
  }));
  outcomes.add(_runCase('E2E-05', () {
    final entry = name('missing');
    ks.delete(entry);
    try {
      ks.get(entry);
      throw _Assertion('get of a missing entry must fail');
    } on ks.KylinKeystoreError catch (error) {
      _check(error.code == 'not_found', 'expected not_found');
    }
    ks.set(entry, 'usable');
    _check(ks.get(entry).expose() == 'usable', 'entry unusable after not_found');
  }));
  outcomes.add(_runCase('E2E-06', () {
    final entry = name('delete-idempotent');
    ks.delete(entry);
    ks.delete(entry);
    _check(!ks.exists(entry), 'entry must not exist');
  }));
  outcomes.add(_runCase('E2E-07', () {
    final present = name('exists-present');
    final absent = name('exists-absent');
    ks.set(present, 'v');
    ks.delete(absent);
    _check(ks.exists(present), 'present entry reports exists=false');
    _check(!ks.exists(absent), 'absent entry reports exists=true');
  }));
  outcomes.add(_runCase('E2E-08', () {
    final entry = name('empty');
    ks.set(entry, '');
    final secret = ks.get(entry);
    _check(secret.expose() == '', 'empty value mismatch');
    _check(secret.isEmpty, 'isEmpty must be true');
    _check(ks.exists(entry), 'empty value must still exist');
  }));
  outcomes.add(_runCase('E2E-09', () {
    final entry = name('unicode');
    ks.set(entry, _unicodeValue);
    _check(ks.get(entry).expose() == _unicodeValue, 'unicode round trip mismatch');
  }));
  outcomes.add(_runCase('E2E-10', () {
    final entry = name('long');
    ks.set(entry, _longValue);
    _check(ks.get(entry).expose() == _longValue, 'long value mismatch');
  }));
  outcomes.add(_runCase('E2E-11', () {
    final entry = name('embedded-nul');
    try {
      ks.set(entry, 'a\u0000b');
      throw _Assertion('an embedded NUL must be rejected');
    } on ks.KylinKeystoreError catch (error) {
      _check(error.code == 'invalid_arg', 'expected invalid_arg');
    }
    _check(!ks.exists(entry), 'rejected value must not be stored');
  }));
  outcomes.add(_runCase('E2E-12', () {
    final entry = name('invalid-utf8');
    try {
      ks.set(entry, '\uD800');
      throw _Assertion('a lone surrogate must be rejected');
    } on ks.KylinKeystoreError catch (error) {
      _check(error.code == 'invalid_utf8', 'expected invalid_utf8');
    }
    _check(!ks.exists(entry), 'rejected value must not be stored');
  }));
  outcomes.add(_runCase('E2E-13', () {
    throw _Skip('cross_language_harness');
  }));
  outcomes.add(_runCase('E2E-14', () {
    final entry = name('masking');
    ks.set(entry, _sentinel);
    final secret = ks.get(entry);
    _check(secret.expose() == _sentinel, 'expose must return the value');
    _check(secret.toString() == _mask, 'toString must be masked');
    for (final rendering in <String>['$secret', secret.toString()]) {
      _check(!rendering.contains(_sentinel), 'rendering leaked the value');
    }
  }));
  outcomes.add(_runCase('E2E-15', () {
    final entry = name('error-text');
    ks.set(entry, _sentinel);
    final missing = name('error-text-missing');
    ks.delete(missing);
    try {
      ks.get(missing);
      throw _Assertion('a missing entry must report an error');
    } on ks.KylinKeystoreError catch (error) {
      _check(error.code == 'not_found', 'expected not_found');
      _check(!error.toString().contains(_sentinel), 'error text leaked the value');
    }
    try {
      ks.set(missing, '$_sentinel\u0000');
      throw _Assertion('an embedded NUL must report an error');
    } on ks.KylinKeystoreError catch (error) {
      _check(!error.toString().contains(_sentinel), 'error text leaked the value');
    }
  }));

  _emit('E2E-16', 'skip', 'thread_harness');
  _emit('E2E-17', 'skip', 'requires_no_dbus_session');
  _emit('E2E-18', 'skip', 'multi_process_harness');

  for (final entry in created) {
    try {
      ks.delete(entry);
    } on ks.KylinKeystoreError catch (_) {
      // best-effort cleanup
    }
  }
  for (final outcome in outcomes) {
    if (!outcome) return 1;
  }
  return 0;
}

int _loadFailureExit(ks.KylinKeystoreError error) {
  if (error.code == 'backend_unavailable' && error.op != 'load') return 3;
  return 2;
}

/// Runs the CLI contract and returns the process exit code.
int run(List<String> args) {
  if (args.isEmpty || args[0] == '-h' || args[0] == '--help') {
    stdout.writeln(_usage);
    return 0;
  }
  final op = args[0];

  try {
    ks.backendName();
  } on ks.KylinKeystoreError catch (error) {
    stderr.writeln('kylinkeystore: ${error.code}');
    return _loadFailureExit(error);
  }

  try {
    switch (op) {
      case '--self-test':
        return _selfTest();
      case '--backend':
        stdout.writeln(ks.backendName());
        return 0;
      case '--set':
        if (args.length != 2) {
          stderr.writeln(_usage);
          return 1;
        }
        ks.set(args[1], _readStdinValue());
        stdout.writeln('ok');
        return 0;
      case '--get':
        if (args.length != 2) {
          stderr.writeln(_usage);
          return 1;
        }
        final value = ks.get(args[1]).expose();
        stdout.writeln('size=${utf8.encode(value).length} sha256=${_sha256Prefix(value)}');
        return 0;
      case '--delete':
        if (args.length != 2) {
          stderr.writeln(_usage);
          return 1;
        }
        ks.delete(args[1]);
        stdout.writeln('ok');
        return 0;
      case '--exists':
        if (args.length != 2) {
          stderr.writeln(_usage);
          return 1;
        }
        stdout.writeln('exists=${ks.exists(args[1])}');
        return 0;
      default:
        stderr.writeln(_usage);
        return 1;
    }
  } on ks.KylinKeystoreError catch (error) {
    stderr.writeln('kylinkeystore $op: ${error.code}');
    return error.code == 'backend_unavailable' ? 3 : 1;
  } catch (_) {
    stderr.writeln('kylinkeystore $op: unexpected_error');
    return 1;
  }
}

// ---------------------------------------------------------------------------
// SHA-256 (the `--get` contract prints size + digest, never the value).
// ---------------------------------------------------------------------------

class _Sha256 {
  final List<int> _state = List<int>.filled(8, 0);
  final List<int> _buffer = List<int>.filled(64, 0);
  int _used = 0;
  int _total = 0;

  _Sha256() {
    _state[0] = 0x6a09e667;
    _state[1] = 0xbb67ae85;
    _state[2] = 0x3c6ef372;
    _state[3] = 0xa54ff53a;
    _state[4] = 0x510e527f;
    _state[5] = 0x9b05688c;
    _state[6] = 0x1f83d9ab;
    _state[7] = 0x5be0cd19;
  }

  int _rotr(int value, int count) =>
      ((value >> count) | (value << (32 - count))) & 0xFFFFFFFF;

  void _update(List<int> bytes) {
    for (final byte in bytes) {
      _buffer[_used++] = byte & 0xFF;
      _total++;
      if (_used == 64) {
        _transform(_buffer);
        _used = 0;
      }
    }
  }

  void _transform(List<int> chunk) {
    final w = List<int>.filled(64, 0);
    for (var i = 0; i < 16; i++) {
      w[i] = ((chunk[i * 4] << 24) |
              (chunk[i * 4 + 1] << 16) |
              (chunk[i * 4 + 2] << 8) |
              chunk[i * 4 + 3]) &
          0xFFFFFFFF;
    }
    for (var i = 16; i < 64; i++) {
      final s0 = _rotr(w[i - 15], 7) ^ _rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      final s1 = _rotr(w[i - 2], 17) ^ _rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xFFFFFFFF;
    }
    var a = _state[0], b = _state[1], c = _state[2], d = _state[3];
    var e = _state[4], f = _state[5], g = _state[6], h = _state[7];
    for (var i = 0; i < 64; i++) {
      final s1 = _rotr(e, 6) ^ _rotr(e, 11) ^ _rotr(e, 25);
      final ch = (e & f) ^ (~e & g);
      final t1 = (h + s1 + ch + _kRound[i] + w[i]) & 0xFFFFFFFF;
      final s0 = _rotr(a, 2) ^ _rotr(a, 13) ^ _rotr(a, 22);
      final maj = (a & b) ^ (a & c) ^ (b & c);
      final t2 = (s0 + maj) & 0xFFFFFFFF;
      h = g;
      g = f;
      f = e;
      e = (d + t1) & 0xFFFFFFFF;
      d = c;
      c = b;
      b = a;
      a = (t1 + t2) & 0xFFFFFFFF;
    }
    _state[0] = (_state[0] + a) & 0xFFFFFFFF;
    _state[1] = (_state[1] + b) & 0xFFFFFFFF;
    _state[2] = (_state[2] + c) & 0xFFFFFFFF;
    _state[3] = (_state[3] + d) & 0xFFFFFFFF;
    _state[4] = (_state[4] + e) & 0xFFFFFFFF;
    _state[5] = (_state[5] + f) & 0xFFFFFFFF;
    _state[6] = (_state[6] + g) & 0xFFFFFFFF;
    _state[7] = (_state[7] + h) & 0xFFFFFFFF;
  }

  List<int> digest(List<int> data) {
    final bits = (_total + data.length) * 8;
    _update(data);
    _update([0x80]);
    while (_used != 56) {
      _update([0x00]);
    }
    final length = List<int>.generate(8, (i) => (bits >> (56 - 8 * i)) & 0xFF);
    _update(length);
    final out = List<int>.filled(32, 0);
    for (var i = 0; i < 8; i++) {
      out[i * 4] = (_state[i] >> 24) & 0xFF;
      out[i * 4 + 1] = (_state[i] >> 16) & 0xFF;
      out[i * 4 + 2] = (_state[i] >> 8) & 0xFF;
      out[i * 4 + 3] = _state[i] & 0xFF;
    }
    return out;
  }

  static const List<int> _kRound = [
    0x428a2f98, 0x71374491, 0xb5c0fbcf, 0xe9b5dba5, 0x3956c25b, 0x59f111f1,
    0x923f82a4, 0xab1c5ed5, 0xd807aa98, 0x12835b01, 0x243185be, 0x550c7dc3,
    0x72be5d74, 0x80deb1fe, 0x9bdc06a7, 0xc19bf174, 0xe49b69c1, 0xefbe4786,
    0x0fc19dc6, 0x240ca1cc, 0x2de92c6f, 0x4a7484aa, 0x5cb0a9dc, 0x76f988da,
    0x983e5152, 0xa831c66d, 0xb00327c8, 0xbf597fc7, 0xc6e00bf3, 0xd5a79147,
    0x06ca6351, 0x14292967, 0x27b70a85, 0x2e1b2138, 0x4d2c6dfc, 0x53380d13,
    0x650a7354, 0x766a0abb, 0x81c2c92e, 0x92722c85, 0xa2bfe8a1, 0xa81a664b,
    0xc24b8b70, 0xc76c51a3, 0xd192e819, 0xd6990624, 0xf40e3585, 0x106aa070,
    0x19a4c116, 0x1e376c08, 0x2748774c, 0x34b0bcb5, 0x391c0cb3, 0x4ed8aa4a,
    0x5b9cca4f, 0x682e6ff3, 0x748f82ee, 0x78a5636f, 0x84c87814, 0x8cc70208,
    0x90befffa, 0xa4506ceb, 0xbef9a3f7, 0xc67178f2,
  ];
}
