import 'package:flutter_test/flutter_test.dart';
import 'package:integration_test/integration_test.dart';
import 'package:sample_ios_dart_test/main.dart' as app;

void main() {
  IntegrationTestWidgetsFlutterBinding.ensureInitialized();

  testWidgets('E2E-23 mobile smoke', (tester) async {
    app.main();
    await tester.pumpAndSettle();

    await tester.tap(find.text('Run self-test (E2E-23)'));
    await tester.pumpAndSettle();

    expect(find.textContaining('E2E-23 PASS'), findsOneWidget);
  });
}
