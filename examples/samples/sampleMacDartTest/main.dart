// Thin entry point for `sampleMacDartTest`.
//
// The CLI + self-test implementation is shared (`../_shared/dart/sample.dart`);
// this file only forwards the exit code.

import 'dart:io';

import '../_shared/dart/sample.dart' as sample;

void main(List<String> args) {
  exit(sample.run(args));
}
