// End-to-end tests for the Dart wrapper against the real OS keystore.
//
// Run: cd wrappers/dart && dart test
// Every test uses a unique secret name and deletes it afterwards.
import 'dart:io';

import 'package:kylinkeystore/kylinkeystore.dart';
import 'package:test/test.dart';

var _counter = 0;

String uniqueName(String label) {
  _counter++;
  return 'kylinkeystore.wrapper-dart.test.$label.$pid.${DateTime.now()
          .microsecondsSinceEpoch}.$_counter';
}

void main() {
  tearDown(() {
    // Nothing to do: every test cleans up its own names below.
  });

  group('round trip', () {
    test('set/get/exists/delete', () {
      final name = uniqueName('round-trip');
      const value = 'correct horse battery staple';
      try {
        expect(exists(name), isFalse);
        set(name, value);
        expect(exists(name), isTrue);
        expect(get(name).expose(), value);
        delete(name);
        expect(exists(name), isFalse);
        expect(() => get(name),
            throwsA(predicate<KylinKeystoreError>((e) => e.code == codeNotFound)));
      } finally {
        delete(name);
      }
    });

    test('overwrite replaces the previous value', () {
      final name = uniqueName('overwrite');
      try {
        set(name, 'first');
        set(name, 'second');
        expect(get(name).expose(), 'second');
      } finally {
        delete(name);
      }
    });

    test('missing secret raises not_found', () {
      final name = uniqueName('missing');
      expect(() => get(name),
          throwsA(predicate<KylinKeystoreError>((e) => e.code == codeNotFound)));
      expect(exists(name), isFalse);
    });

    test('deleting a missing secret is not an error', () {
      final name = uniqueName('delete-missing');
      delete(name);
      delete(name);
    });

    test('empty value round trips', () {
      final name = uniqueName('empty');
      try {
        set(name, '');
        final secret = get(name);
        expect(secret.expose(), isEmpty);
        expect(secret.isEmpty, isTrue);
      } finally {
        delete(name);
      }
    });

    test('unicode value round trips', () {
      final name = uniqueName('unicode');
      const value = '密钥-🔑-café-ß-日本語';
      try {
        set(name, value);
        expect(get(name).expose(), value);
      } finally {
        delete(name);
      }
    });

    test('long value round trips (buffer doubling)', () {
      final name = uniqueName('long');
      // Windows Credential Manager rejects secrets around 1400+ bytes, so the
      // cross-language fixture (and this test) stay at 1200. This size forces
      // the get() buffer past its 1024-byte start.
      const value = 'k';
      final long = value * 1200;
      try {
        set(name, long);
        expect(get(name).expose(), long);
      } finally {
        delete(name);
      }
    });
  });

  group('guards', () {
    test('embedded NUL is rejected', () {
      expect(() => set('kylinkeystore.test.nul', 'a\x00b'),
          throwsA(predicate<KylinKeystoreError>((e) => e.code == codeInvalidArg)));
      expect(() => get('a\x00b'),
          throwsA(predicate<KylinKeystoreError>((e) => e.code == codeInvalidArg)));
      expect(() => delete('a\x00b'),
          throwsA(predicate<KylinKeystoreError>((e) => e.code == codeInvalidArg)));
      expect(() => exists('a\x00b'),
          throwsA(predicate<KylinKeystoreError>((e) => e.code == codeInvalidArg)));
    });

    test('lone surrogate is rejected', () {
      // Dart strings are UTF-16 and can hold a lone surrogate; the wrapper
      // must reject it as invalid_utf8 instead of encoding U+FFFD.
      expect(
        () => set(uniqueName('surrogate'), 'bad\uD800tail'),
        throwsA(predicate<KylinKeystoreError>(
            (e) => e.code == codeInvalidUtf8)),
      );
      expect(
        () => get('bad\uD800'),
        throwsA(predicate<KylinKeystoreError>(
            (e) => e.code == codeInvalidUtf8)),
      );
    });

    test('error message never contains the value', () {
      try {
        set('kylinkeystore.test.nul', 's3cr3t-value\x00');
        fail('expected KylinKeystoreError');
      } on KylinKeystoreError catch (error) {
        expect(error.toString(), isNot(contains('s3cr3t-value')));
      }
    });
  });

  group('redaction', () {
    test('secret never renders the value', () {
      final name = uniqueName('redaction');
      const value = 'hunter2-do-not-print';
      try {
        set(name, value);
        final secret = get(name);
        expect(secret.toString(), '****');
        expect(secret.toString(), isNot(contains(value)));
        expect(secret.expose(), value);
      } finally {
        delete(name);
      }
    });
  });

  test('backend name is stable', () {
    expect(backendName(), 'os-keystore');
  });
}
