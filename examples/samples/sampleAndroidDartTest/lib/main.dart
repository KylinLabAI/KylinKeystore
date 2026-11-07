import 'dart:math';

import 'package:flutter/material.dart';
import 'package:kylinkeystore_flutter/kylinkeystore_flutter.dart';

/// Android Dart GUI sample: the five operations plus the in-app self-test
/// (E2E-23). No secret value is ever rendered — only name, length, and
/// existence. The Android Keystore context is initialised by the
/// `kylinkeystore_flutter` plugin before the first call.
void main() => runApp(const MyApp());

class MyApp extends StatelessWidget {
  const MyApp({super.key});

  @override
  Widget build(BuildContext context) => MaterialApp(
        title: 'KylinKeystore Android Dart sample',
        home: const SamplePage(),
      );
}

class SamplePage extends StatefulWidget {
  const SamplePage({super.key});

  @override
  State<SamplePage> createState() => _SamplePageState();
}

class _SamplePageState extends State<SamplePage> {
  final _name = TextEditingController(text: 'sample-android-dart/entry');
  final _value = TextEditingController();
  String _output = 'ready';

  @override
  void dispose() {
    _name.dispose();
    _value.dispose();
    super.dispose();
  }

  void _run(String Function() action) {
    try {
      setState(() => _output = action());
    } catch (failure) {
      setState(() => _output = 'error: $failure');
    }
  }

  @override
  Widget build(BuildContext context) => Scaffold(
        appBar: AppBar(title: const Text('KylinKeystore — Android Dart')),
        body: Padding(
          padding: const EdgeInsets.all(16),
          child: ListView(
            children: [
              Text(_output, style: const TextStyle(fontFamily: 'monospace')),
              TextField(
                controller: _name,
                decoration: const InputDecoration(labelText: 'entry name'),
              ),
              TextField(
                controller: _value,
                obscureText: true,
                decoration: const InputDecoration(
                    labelText: 'value (sent to the keystore, never displayed)'),
              ),
              Wrap(spacing: 8, children: [
                OutlinedButton(
                  onPressed: () => _run(() => 'backend: ${backendName()}'),
                  child: const Text('Backend'),
                ),
                OutlinedButton(
                  onPressed: () => _run(() {
                    final name = _name.text;
                    final value = _value.text;
                    set(name, value);
                    _value.clear();
                    return 'stored $name (${value.length} chars)';
                  }),
                  child: const Text('Set'),
                ),
                OutlinedButton(
                  onPressed: () => _run(() {
                    final secret = get(_name.text);
                    return 'get ${_name.text}: $secret '
                        '(${secret.expose().length} chars)';
                  }),
                  child: const Text('Get'),
                ),
                OutlinedButton(
                  onPressed: () => _run(() {
                    delete(_name.text);
                    return 'deleted ${_name.text}';
                  }),
                  child: const Text('Delete'),
                ),
                OutlinedButton(
                  onPressed: () => _run(
                      () => 'exists ${_name.text}: ${exists(_name.text)}'),
                  child: const Text('Exists'),
                ),
                ElevatedButton(
                  onPressed: () => _run(selfTest),
                  child: const Text('Run self-test (E2E-23)'),
                ),
              ]),
            ],
          ),
        ),
      );

  String selfTest() {
    final entry = 'sample-android-dart/self-test/${Random().nextInt(1 << 32)}';
    final value = 'value-${Random().nextInt(1 << 32)}';
    final lines = <String>[];
    var passed = 0;
    var total = 0;

    void check(String label, void Function() body) {
      total += 1;
      try {
        body();
        passed += 1;
        lines.add('PASS $label');
      } catch (failure) {
        lines.add('FAIL $label: $failure');
      }
    }

    check('set/get round trip', () {
      set(entry, value);
      if (get(entry).expose() != value) throw 'value mismatch';
      if (get(entry).toString() != '****') throw 'Secret.toString leaked';
    });
    check('overwrite', () {
      set(entry, 'second');
      if (get(entry).expose() != 'second') throw 'overwrite failed';
    });
    check('exists', () {
      if (!exists(entry)) throw 'exists false after set';
    });
    check('missing get is not_found', () {
      try {
        get('$entry-missing');
        throw 'missing lookup succeeded';
      } on KylinKeystoreError catch (failure) {
        if (failure.code != codeNotFound) throw 'code was ${failure.code}';
      }
    });
    check('delete', () {
      delete(entry);
      if (exists(entry)) throw 'entry survived delete';
    });
    check('delete missing is ok', () => delete(entry));
    check('backend', () {
      if (backendName() != 'os-keystore') throw 'backend ${backendName()}';
    });

    lines.add(passed == total
        ? 'E2E-23 PASS $passed/$total'
        : 'E2E-23 FAIL ${total - passed}/$total');
    return lines.join('\n');
  }
}
