// sampleMacDartTest — thin CLI client for the KylinKeystore Dart wrapper.
//
// The sample is glue only: it parses argv, reads a value from stdin, and calls
// the public functions of wrappers/dart. It contains no keystore logic, no
// retries, and no storage of its own.
//
// The secret value never appears on argv and never reaches stdout/stderr:
//   --set <name>      value from stdin
//   --get <name>      prints  len=<n> sha256=<first 16 hex chars>
//   --exists <name>   prints  1 or 0
//   --delete <name>   prints  ok
//   --backend         prints  the wrapper's backend name
//   --self-test       runs the shared in-process case subset
//
// Exit codes: 0 pass, 1 assertion/usage/error, 2 core library not loadable,
// 3 backend unavailable.

import 'dart:convert';
import 'dart:io';
import 'dart:isolate';
import 'dart:typed_data';

import 'package:kylinkeystore/kylinkeystore.dart';

const String _sample = 'sampleMacDartTest';

const String _usage =
    'usage: main.dart --self-test | --backend | --set <name> | --get <name> | '
    '--delete <name> | --exists <name>\n'
    '  the value for --set is read from stdin (never from argv)';

int _usageError(String detail) {
  stderr.writeln('usage error: $detail');
  stderr.writeln(_usage);
  return 1;
}

/// Read all of stdin, then drop one trailing newline so a line-oriented
/// producer works.
Future<String> _readStdinValue() async {
  var value = await utf8.decodeStream(stdin);
  if (value.endsWith('\n')) value = value.substring(0, value.length - 1);
  if (value.endsWith('\r')) value = value.substring(0, value.length - 1);
  return value;
}

/// A wrapper failure maps onto the shared exit contract.
int _exitCodeFor(KylinKeystoreError error) {
  if (error.code == codeBackendUnavailable) {
    return error.op == 'load' ? 2 : 3;
  }
  return 1;
}

void _reportError(KylinKeystoreError error) {
  stderr.writeln('error: ${error.code} (op=${error.op})');
}

// ---------------------------------------------------------------------------
// SHA-256 — used only to prove two values are byte-identical without printing
// either of them. Standard FIPS 180-4 implementation, no external dependency.
// ---------------------------------------------------------------------------
String _sha256Hex(String text) {
  const List<int> k = [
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
  final List<int> h = [
    0x6a09e667, 0xbb67ae85, 0x3c6ef372, 0xa54ff53a, 0x510e527f, 0x9b05688c,
    0x1f83d9ab, 0x5be0cd19,
  ];

  final message = <int>[...utf8.encode(text)];
  final int bitLength = message.length * 8;
  message.add(0x80);
  while (message.length % 64 != 56) {
    message.add(0);
  }
  for (var i = 7; i >= 0; i--) {
    message.add((bitLength >> (8 * i)) & 0xff);
  }

  int rotr(int x, int n) => ((x >> n) | (x << (32 - n))) & 0xffffffff;

  for (var offset = 0; offset < message.length; offset += 64) {
    final w = Uint32List(64);
    for (var i = 0; i < 16; i++) {
      final base = offset + 4 * i;
      w[i] = (message[base] << 24) |
          (message[base + 1] << 16) |
          (message[base + 2] << 8) |
          message[base + 3];
    }
    for (var i = 16; i < 64; i++) {
      final s0 = rotr(w[i - 15], 7) ^ rotr(w[i - 15], 18) ^ (w[i - 15] >> 3);
      final s1 = rotr(w[i - 2], 17) ^ rotr(w[i - 2], 19) ^ (w[i - 2] >> 10);
      w[i] = (w[i - 16] + s0 + w[i - 7] + s1) & 0xffffffff;
    }
    var a = h[0], b = h[1], c = h[2], d = h[3];
    var e = h[4], f = h[5], g = h[6], hh = h[7];
    for (var i = 0; i < 64; i++) {
      final s1 = rotr(e, 6) ^ rotr(e, 11) ^ rotr(e, 25);
      final ch = (e & f) ^ ((~e & 0xffffffff) & g);
      final temp1 = (hh + s1 + ch + k[i] + w[i]) & 0xffffffff;
      final s0 = rotr(a, 2) ^ rotr(a, 13) ^ rotr(a, 22);
      final maj = (a & b) ^ (a & c) ^ (b & c);
      final temp2 = (s0 + maj) & 0xffffffff;
      hh = g;
      g = f;
      f = e;
      e = (d + temp1) & 0xffffffff;
      d = c;
      c = b;
      b = a;
      a = (temp1 + temp2) & 0xffffffff;
    }
    h[0] = (h[0] + a) & 0xffffffff;
    h[1] = (h[1] + b) & 0xffffffff;
    h[2] = (h[2] + c) & 0xffffffff;
    h[3] = (h[3] + d) & 0xffffffff;
    h[4] = (h[4] + e) & 0xffffffff;
    h[5] = (h[5] + f) & 0xffffffff;
    h[6] = (h[6] + g) & 0xffffffff;
    h[7] = (h[7] + hh) & 0xffffffff;
  }

  return h.map((word) => word.toRadixString(16).padLeft(8, '0')).join();
}

String _digestPrefix(String value) => _sha256Hex(value).substring(0, 16);

// ---------------------------------------------------------------------------
// Self-test
// ---------------------------------------------------------------------------
typedef Outcome = ({String result, String reason});

Outcome _pass(String reason) => (result: 'pass', reason: reason);
Outcome _fail(String reason) => (result: 'fail', reason: reason);
Outcome _skip(String reason) => (result: 'skip', reason: reason);

/// An assertion inside a case; the message is the reason token.
class CaseFail implements Exception {
  final String reason;
  CaseFail(this.reason);
}

void _expect(bool condition, String reason) {
  if (!condition) throw CaseFail(reason);
}

class SelfTest {
  final String namespace = 'kylinkeystore.sample.$_sample.$pid';

  final List<String> names = [];
  final List<String> lines = [];
  bool anyFail = false;
  bool loadFailed = false;
  bool backendUnavailable = false;

  String name(String suffix) {
    final full = '$namespace.$suffix';
    names.add(full);
    return full;
  }

  void skip(String caseId, String reason) {
    lines.add('case=$caseId result=skip reason=$reason');
  }

  Future<void> runCase(
    String caseId,
    Future<Outcome> Function() body,
  ) async {
    Outcome outcome;
    try {
      outcome = await body();
    } on CaseFail catch (failure) {
      outcome = _fail(failure.reason);
    } on KylinKeystoreError catch (error) {
      if (error.code == codeBackendUnavailable) {
        if (error.op == 'load') {
          loadFailed = true;
        } else {
          backendUnavailable = true;
        }
      }
      outcome = _fail(error.code);
    } catch (_) {
      outcome = _fail('exception');
    }
    if (outcome.result == 'fail') anyFail = true;
    lines.add('case=$caseId result=${outcome.result} reason=${outcome.reason}');
  }

  Future<int> run() async {
    await runCase('E2E-01', _caseLoad);
    await runCase('E2E-02', _caseBackendIdentity);
    await runCase('E2E-03', _caseRoundTrip);
    await runCase('E2E-04', _caseOverwrite);
    await runCase('E2E-05', _caseMissingGet);
    await runCase('E2E-06', _caseDeleteIdempotent);
    await runCase('E2E-07', _caseExistsSemantics);
    await runCase('E2E-08', _caseEmptyValue);
    await runCase('E2E-09', _caseUnicode);
    await runCase('E2E-10', _caseLongValue);
    skip('E2E-13', 'cross_process');
    await runCase('E2E-14', _caseMasking);
    await runCase('E2E-15', _caseErrorText);
    await runCase('E2E-16', _caseThreadIsolation);
    skip('E2E-17', 'requires_no_backend_host');
    skip('E2E-18', 'cross_process');

    for (final stored in names) {
      try {
        delete(stored); // best effort
      } on KylinKeystoreError catch (_) {
        // a load failure makes cleanup impossible by design
      }
    }
    for (final line in lines) {
      stdout.writeln(line);
    }
    if (loadFailed) return 2;
    if (backendUnavailable) return 3;
    return anyFail ? 1 : 0;
  }

  Future<Outcome> _caseLoad() async {
    _expect(backendName() == 'os-keystore', 'unexpected_backend');
    return _pass('ok');
  }

  Future<Outcome> _caseBackendIdentity() async {
    _expect(backendName() == 'os-keystore', 'unexpected_backend');
    return _pass('ok');
  }

  Future<Outcome> _caseRoundTrip() async {
    final target = name('e2e03');
    delete(target);
    _expect(!exists(target), 'exists_after_delete');
    const value = 'correct horse battery staple';
    set(target, value);
    _expect(get(target).expose() == value, 'value_mismatch');
    _expect(exists(target), 'exists_after_set');
    delete(target);
    _expect(!exists(target), 'exists_after_second_delete');
    return _pass('ok');
  }

  Future<Outcome> _caseOverwrite() async {
    final target = name('e2e04');
    delete(target);
    set(target, 'first-value');
    set(target, 'second-value');
    _expect(get(target).expose() == 'second-value', 'not_overwritten');
    _expect(exists(target), 'exists_after_overwrite');
    delete(target);
    return _pass('ok');
  }

  Future<Outcome> _caseMissingGet() async {
    final target = name('e2e05');
    delete(target);
    var notFound = false;
    try {
      get(target);
    } on KylinKeystoreError catch (error) {
      notFound = error.code == codeNotFound;
    }
    _expect(notFound, 'expected_not_found');
    // The process must stay usable: a following operation succeeds.
    _expect(!exists(name('e2e05.absent')), 'unexpected_exists');
    return _pass('ok');
  }

  Future<Outcome> _caseDeleteIdempotent() async {
    final target = name('e2e06');
    delete(target);
    delete(target);
    _expect(!exists(target), 'exists_after_delete');
    return _pass('ok');
  }

  Future<Outcome> _caseExistsSemantics() async {
    final present = name('e2e07.present');
    final absent = name('e2e07.absent');
    delete(absent);
    set(present, 'present');
    _expect(exists(present), 'expected_1');
    _expect(!exists(absent), 'expected_0');
    delete(present);
    return _pass('ok');
  }

  Future<Outcome> _caseEmptyValue() async {
    final target = name('e2e08');
    delete(target);
    set(target, '');
    _expect(get(target).isEmpty, 'expected_empty');
    _expect(exists(target), 'exists_after_empty_set');
    delete(target);
    return _pass('ok');
  }

  Future<Outcome> _caseUnicode() async {
    final target = name('e2e09');
    const value = '密钥-🔑-café-ß-日本語';
    delete(target);
    set(target, value);
    final same = get(target).expose() == value;
    delete(target);
    _expect(same, 'value_mismatch');
    return _pass('ok');
  }

  Future<Outcome> _caseLongValue() async {
    final target = name('e2e10');
    final value = 'k' * 1200;
    delete(target);
    set(target, value);
    final same = get(target).expose() == value;
    delete(target);
    _expect(same, 'value_mismatch');
    return _pass('ok');
  }

  Future<Outcome> _caseMasking() async {
    final target = name('e2e14');
    const value = 'masking-sentinel-value';
    try {
      delete(target);
      set(target, value);
    } on KylinKeystoreError catch (_) {
      return _skip('requires_backend');
    }
    final secret = get(target);
    final rendered = secret.toString();
    delete(target);
    _expect(rendered.contains('****'), 'mask_missing');
    _expect(!rendered.contains(value), 'value_in_render');
    _expect(secret.expose() == value, 'expose_mismatch');
    return _pass('masked_renderings');
  }

  Future<Outcome> _caseErrorText() async {
    const sentinel = 'SENTINEL-DO-NOT-LEAK';
    // invalid_arg: rejected by the wrapper guard before the keystore is
    // touched; the message must not echo the value.
    var invalidArg = false;
    try {
      set('e2e15\u0000name', sentinel);
    } on KylinKeystoreError catch (error) {
      _expect(error.code == codeInvalidArg, 'wrong_code');
      _expect(!error.toString().contains(sentinel), 'sentinel_leaked');
      invalidArg = true;
    }
    _expect(invalidArg, 'expected_invalid_arg');
    // not_found: the detail text names the secret, never its value.
    final absent = name('e2e15.absent');
    delete(absent);
    var notFound = false;
    try {
      get(absent);
    } on KylinKeystoreError catch (error) {
      _expect(error.code == codeNotFound, 'expected_not_found');
      _expect(!error.toString().contains(sentinel), 'sentinel_leaked');
      notFound = true;
    }
    _expect(notFound, 'expected_not_found');
    return _pass('ok');
  }

  /// Two background isolates each read their own thread-local last-error text.
  Future<Outcome> _caseThreadIsolation() async {
    final alpha = name('e2e16.alpha');
    final beta = name('e2e16.beta');
    delete(alpha);
    delete(beta);
    final alphaDetail = await Isolate.run(() => _failureDetail(alpha));
    final betaDetail = await Isolate.run(() => _failureDetail(beta));
    _expect(alphaDetail.contains('alpha'), 'missing_alpha_detail');
    _expect(betaDetail.contains('beta'), 'missing_beta_detail');
    _expect(!alphaDetail.contains('beta'), 'cross_thread_contamination');
    _expect(!betaDetail.contains('alpha'), 'cross_thread_contamination');
    return _pass('ok');
  }
}

/// Read a missing entry and return the error's detail text. Runs on a
/// background isolate, which has its own OS thread and its own library state.
String _failureDetail(String name) {
  try {
    get(name);
    return '';
  } on KylinKeystoreError catch (error) {
    return error.detail;
  }
}

// ---------------------------------------------------------------------------
// CLI
// ---------------------------------------------------------------------------
Future<int> _run(List<String> argv) async {
  if (argv.isEmpty) return _usageError('missing command');
  final command = argv.first;

  if (command == '--self-test') {
    if (argv.length != 1) return _usageError('--self-test takes no arguments');
    return SelfTest().run();
  }

  if (command == '--backend') {
    if (argv.length != 1) return _usageError('--backend takes no arguments');
    try {
      stdout.writeln(backendName());
      return 0;
    } on KylinKeystoreError catch (error) {
      _reportError(error);
      return _exitCodeFor(error);
    }
  }

  if (command == '--set' ||
      command == '--get' ||
      command == '--delete' ||
      command == '--exists') {
    if (argv.length != 2) {
      return _usageError('$command takes exactly one name argument');
    }
    final target = argv[1];
    try {
      switch (command) {
        case '--set':
          set(target, await _readStdinValue());
          stdout.writeln('ok');
          return 0;
        case '--get':
          final value = get(target).expose();
          stdout.writeln(
            'len=${utf8.encode(value).length} sha256=${_digestPrefix(value)}',
          );
          return 0;
        case '--delete':
          delete(target);
          stdout.writeln('ok');
          return 0;
        default:
          stdout.writeln(exists(target) ? '1' : '0');
          return 0;
      }
    } on KylinKeystoreError catch (error) {
      _reportError(error);
      return _exitCodeFor(error);
    }
  }

  return _usageError('unknown command: $command');
}

Future<void> main(List<String> argv) async {
  exitCode = await _run(argv);
}
