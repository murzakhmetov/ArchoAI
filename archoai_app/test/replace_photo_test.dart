// r5-2: replacing the photo of an artifact that already has a 3D model asks
// first whether to make the model again (it uses one Tripo credit). Declining
// or dismissing keeps the model and replaces the photo only; no paid Tripo call
// is made. With no model the 3D scan starts as before.
// r5-19: while the model is made, the overlay shows one percentage, not two
// that disagree.
// Fakes: the photo picker's method channel, the photo store and the Tripo
// HTTP client. No camera, no server, no network.
import 'dart:convert';
import 'dart:io';

import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:archoai_app/services/tripo_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

class _Artifacts implements ArtifactsSource {
  _Artifacts(this.list);
  final List<ArtifactModel> list;

  @override
  Future<List<ArtifactModel>> load() async => list;

  @override
  Stream<List<ArtifactModel>> stream() => const Stream.empty();
}

class _Photos implements ArtifactPhotoStore {
  final List<String> uploaded = [];
  final List<String> saved = [];

  @override
  Future<String> upload(String artifactId, String filePath) async {
    uploaded.add(artifactId);
    return 'https://example.test/$artifactId.jpg';
  }

  @override
  Future<void> saveUrl(String artifactId, String url) async => saved.add(url);
}

http.Response _json(Object body) =>
    http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json'});

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  const channel = MethodChannel('plugins.flutter.io/image_picker');
  late Directory tmp;
  late File photo;
  late List<http.Request> tripoRequests;
  late _Photos photos;

  setUp(() {
    SharedPreferences.setMockInitialValues({});
    tmp = Directory.systemTemp.createTempSync('replace_photo_');
    photo = File('${tmp.path}/new.jpg')..writeAsBytesSync(List.filled(32, 7));
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(channel, (call) async => photo.path);

    tripoRequests = [];
    photos = _Photos();
    TripoService.useForTesting(TripoService(
      apiKey: 'test-key',
      client: MockClient((request) async {
        tripoRequests.add(request);
        if (request.url.path.endsWith('/files')) return _json({'code': 0, 'data': {'file_token': 'tok'}});
        if (request.url.path.endsWith('/generation/image-to-model')) {
          return _json({'code': 0, 'data': {'task_id': 't1'}});
        }
        // The task keeps running: 60 % Tripo progress.
        return _json({
          'code': 0,
          'data': {'task_id': 't1', 'status': 'running', 'progress': 60},
        });
      }),
    ));
  });

  tearDown(() {
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(channel, null);
    TripoService.useForTesting(null);
    if (tmp.existsSync()) tmp.deleteSync(recursive: true);
  });

  bool paidCallMade() => tripoRequests.any((r) => r.url.path.endsWith('/generation/image-to-model'));

  ArtifactModel artifact({String? modelUrl}) => ArtifactModel(
        id: 'a1',
        name: 'Амфора',
        imagePath: 'https://example.test/a1.jpg',
        modelUrl: modelUrl,
        createdAt: DateTime.utc(2026, 12, 1),
      );

  Future<void> pumpScreen(WidgetTester tester, ArtifactModel a) async {
    tester.view.physicalSize = const Size(800, 3000);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(
      home: ArtifactsScreen(artifactsSource: _Artifacts([a]), photoStore: photos),
    ));
    await tester.pump();
    await tester.pump();
  }

  /// Lets the real file reads and the fake server answers run.
  Future<void> settle(WidgetTester tester) async {
    for (var i = 0; i < 20; i++) {
      await tester.runAsync(() => Future<void>.delayed(const Duration(milliseconds: 60)));
      await tester.pump(const Duration(milliseconds: 100));
    }
  }

  /// The "ФОТО" button of the card, then the camera in the chooser.
  Future<void> startPhotoChange(WidgetTester tester) async {
    await tester.tap(find.text('ФОТО '));
    await tester.pumpAndSettle();
    await tester.tap(find.byIcon(Icons.camera_alt_rounded));
    await tester.pumpAndSettle();
  }

  testWidgets('a model exists, user declines: only the photo is replaced, Tripo is not called', (tester) async {
    await pumpScreen(tester, artifact(modelUrl: 'https://example.test/a1.glb'));
    await startPhotoChange(tester);

    expect(find.text('Заменить 3D-модель?'), findsOneWidget);
    expect(find.textContaining('кредит Tripo'), findsOneWidget);
    await tester.tap(find.byKey(const Key('keep-model')));
    await settle(tester);

    expect(photos.uploaded, ['a1']);
    expect(photos.saved, hasLength(1));
    expect(paidCallMade(), isFalse);
    expect(tripoRequests, isEmpty);
    expect(find.text('Фото заменено, 3D-модель осталась прежней'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a model exists, dialog dismissed: same as declining', (tester) async {
    await pumpScreen(tester, artifact(modelUrl: 'https://example.test/a1.glb'));
    await startPhotoChange(tester);

    await tester.tapAt(const Offset(5, 5)); // the barrier
    await settle(tester);

    expect(find.text('Заменить 3D-модель?'), findsNothing);
    expect(photos.uploaded, ['a1']);
    expect(paidCallMade(), isFalse);
    expect(find.text('Фото заменено, 3D-модель осталась прежней'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a model exists, user agrees: the model is made again and the overlay shows one percentage',
      (tester) async {
    await pumpScreen(tester, artifact(modelUrl: 'https://example.test/a1.glb'));
    await startPhotoChange(tester);

    await tester.tap(find.byKey(const Key('replace-model')));
    await settle(tester);

    expect(photos.uploaded, ['a1']);
    expect(paidCallMade(), isTrue);
    // Tripo says 60 %, the overlay's bar says 10 + 60 * 0.8 = 58 %: one number on screen.
    expect(find.text('Создание 3D-сетки... (58%)'), findsOneWidget);

    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 3));
  });

  testWidgets('no model yet: no question, the 3D scan starts as before', (tester) async {
    await pumpScreen(tester, artifact());
    await startPhotoChange(tester);

    expect(find.text('Заменить 3D-модель?'), findsNothing);
    await settle(tester);

    expect(photos.uploaded, ['a1']);
    expect(paidCallMade(), isTrue);

    await tester.pumpWidget(const SizedBox());
    await tester.pump(const Duration(seconds: 3));
  });
}
