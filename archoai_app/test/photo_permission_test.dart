// app-15: after the camera permission was denied, image_picker throws a
// PlatformException. The artifacts screen must tell the user instead of
// doing nothing (an unhandled error in the log). The picker's method channel
// is faked: no camera, no plugin.
import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';

class _NoArtifacts implements ArtifactsSource {
  @override
  Future<List<ArtifactModel>> load() async => const [];

  @override
  Stream<List<ArtifactModel>> stream() => const Stream.empty();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  const channel = MethodChannel('plugins.flutter.io/image_picker');

  setUp(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, (call) async {
      throw PlatformException(code: 'camera_access_denied', message: 'The user did not allow camera access.');
    });
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, null);
  });

  testWidgets('a denied camera permission shows a message', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: _NoArtifacts())));
    await tester.pump();

    // The add button (the floating action button) opens the camera/gallery chooser.
    await tester.tap(find.byType(FloatingActionButton));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.camera_alt_rounded));
    await tester.pump();
    await tester.pump(const Duration(milliseconds: 500));

    expect(find.textContaining('Нет доступа к камере/фото'), findsOneWidget);
    expect(find.textContaining('did not allow camera access'), findsOneWidget);
    expect(tester.takeException(), isNull);

    await tester.pumpWidget(const SizedBox());
  });
}
