import 'package:flutter_test/flutter_test.dart';
import 'package:kylinkeystore_flutter/kylinkeystore_flutter.dart';

void main() {
  test('error type stringifies with the stable code', () {
    final error = KylinKeystoreError(codeNotFound, 'get', 'demo: not found');
    expect(error.toString(), 'kylinkeystore get: not_found: demo: not found');
  });
}
