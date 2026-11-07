import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:sample_android_dart_test/main.dart' as app;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('E2E-23 mobile smoke', (tester) async {
    app.main();
    await tester.pumpAndSettle();

    await tester.tap(find.text('Run self-test (E2E-23)'));
    await tester.pumpAndSettle();

    final output = find.byWidgetPredicate(
      (widget) =>
          widget is Text && (widget.data?.contains('E2E-23 PASS') ?? false),
    );
    expect(output, findsOneWidget);
    final report = tester.widget<Text>(output).data ?? '';
    // Printed so `test/runners/e2e.py` can read the exact pass count.
    print(report);
    expect(report, contains('E2E-23 PASS 7/7'));
  });
}
