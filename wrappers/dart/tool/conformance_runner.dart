// JSON-lines conformance runner for the Dart wrapper.
//
// test/runners/conformance.py starts this process once and sends one JSON
// request per line; each request is answered with exactly one JSON response
// line (same protocol as every other language runner):
//
//   {"op":"set","name":"...","value":"..."} -> {"ok":true}
//   {"op":"get","name":"..."}               -> {"ok":true,"value":"..."}
//   {"op":"delete","name":"..."}            -> {"ok":true}
//   {"op":"exists","name":"..."}            -> {"ok":true,"exists":true}
//   {"op":"backend"}                        -> {"ok":true,"backend":"os-keystore"}
//   failure                                 -> {"ok":false,"error":"<code>","message":"..."}
//
// Values travel only over this pipe; the orchestrator compares them by bytes
// and never prints them.
import 'dart:convert';
import 'dart:io';

import 'package:kylinkeystore/kylinkeystore.dart';

Map<String, Object?> _errorResponse(Object error) {
  if (error is KylinKeystoreError) {
    return {'ok': false, 'error': error.code, 'message': error.toString()};
  }
  return {
    'ok': false,
    'error': codeOther,
    'message': '${error.runtimeType}: $error',
  };
}

Map<String, Object?> handle(Map<String, dynamic> request) {
  final op = request['op'] as String? ?? '';
  final name = request['name'] as String? ?? '';
  try {
    switch (op) {
      case 'set':
        set(name, request['value'] as String? ?? '');
        return {'ok': true};
      case 'get':
        return {'ok': true, 'value': get(name).expose()};
      case 'delete':
        delete(name);
        return {'ok': true};
      case 'exists':
        return {'ok': true, 'exists': exists(name)};
      case 'backend':
        return {'ok': true, 'backend': backendName()};
    }
  } catch (error) {
    return _errorResponse(error);
  }
  return {
    'ok': false,
    'error': codeInvalidArg,
    'message': 'unknown op: $op',
  };
}

void main() {
  stdin
      .transform(utf8.decoder)
      .transform(const LineSplitter())
      .listen((line) {
    if (line.trim().isEmpty) return;
    Map<String, Object?> response;
    try {
      final decoded = jsonDecode(line);
      if (decoded is Map<String, dynamic>) {
        response = handle(decoded);
      } else {
        response = {
          'ok': false,
          'error': codeInvalidArg,
          'message': 'invalid request: not an object',
        };
      }
    } on FormatException catch (error) {
      response = {
        'ok': false,
        'error': codeInvalidArg,
        'message': 'invalid request: ${error.message}',
      };
    }
    stdout.writeln(jsonEncode(response));
  });
}
