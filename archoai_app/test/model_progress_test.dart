// A scanned artifact arrives with status 'processing' and gets its 3D model
// minutes later. The app must say "in progress" (never offer CREATE 3D),
// show the model when it arrives, and give up only after a long wait.
import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/models/model_progress.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/screens/scanner/model_viewer_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:archoai_app/services/language_service.dart';
import 'package:archoai_app/services/tripo_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';

ArtifactModel _row({
  String id = 'a1',
  String status = 'processing',
  String? modelUrl,
  String? localModelPath,
  String? tripoTaskId,
  DateTime? createdAt,
  DateTime? updatedAt,
}) =>
    ArtifactModel(
      id: id,
      name: 'Amphora',
      imagePath: '',
      modelUrl: modelUrl,
      localModelPath: localModelPath,
      tripoTaskId: tripoTaskId,
      status: status,
      createdAt: createdAt ?? DateTime.utc(2026, 12, 1),
      updatedAt: updatedAt,
    );

class _Clock {
  DateTime now = DateTime.utc(2026, 12, 8, 12);
  DateTime call() => now;
  void advance(Duration d) => now = now.add(d);
}

class _Source implements ArtifactsSource {
  _Source(this.first);
  final List<ArtifactModel> first;
  final controller = StreamController<List<ArtifactModel>>();

  @override
  Future<List<ArtifactModel>> load() async => first;

  @override
  Stream<List<ArtifactModel>> stream() => controller.stream;
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('updated_at', () {
    test('is parsed, kept by the local round trip and by copyWith', () {
      final row = ArtifactModel.fromJson({
        'id': 'a1',
        'name': 'Vase',
        'image_path': '',
        'created_at': '2026-12-01T10:00:00Z',
        'updated_at': '2026-12-01T10:05:00Z',
      });
      expect(row.updatedAt, DateTime.utc(2026, 12, 1, 10, 5));
      expect(ArtifactModel.fromJson(row.toJson()).updatedAt, row.updatedAt);
      expect(row.copyWith(name: 'x').updatedAt, row.updatedAt);
    });

    test('a row without it, or with a bad one, has none', () {
      final base = {'id': 'a1', 'name': 'Vase', 'image_path': ''};
      expect(ArtifactModel.fromJson(base).updatedAt, isNull);
      expect(ArtifactModel.fromJson({...base, 'updated_at': 'soon'}).updatedAt, isNull);
      expect(ArtifactModel.fromJson(ArtifactModel.fromJson(base).toJson()).updatedAt, isNull);
    });
  });

  group('ModelProgress', () {
    late _Clock clock;
    late ModelProgress progress;
    setUp(() {
      clock = _Clock();
      progress = ModelProgress(clock: clock.call);
    });

    test('a fresh processing row is being made', () {
      final row = _row(createdAt: clock.now.subtract(const Duration(minutes: 1)));
      progress.observe([row]);
      expect(progress.isMaking(row), isTrue);
    });

    test('a task id on a fresh processing row does not change that', () {
      final row = _row(tripoTaskId: 'task-1', createdAt: clock.now);
      progress.observe([row]);
      expect(progress.isMaking(row), isTrue);
    });

    test('Pi clock hours behind: created 5 h ago but first seen now is still being made', () {
      final row = _row(createdAt: clock.now.subtract(const Duration(hours: 5)));
      progress.observe([row]);
      expect(progress.isMaking(row), isTrue);
      clock.advance(const Duration(minutes: 19));
      expect(progress.isMaking(row), isTrue);
    });

    test('seen for more than 20 minutes and created more than 20 minutes ago is stale', () {
      final row = _row(createdAt: clock.now.subtract(const Duration(minutes: 3)));
      progress.observe([row]);
      clock.advance(const Duration(minutes: 21));
      expect(progress.isMaking(row), isFalse);
    });

    test('seen for a long time but changed a moment ago is not stale', () {
      final created = clock.now.subtract(const Duration(minutes: 3));
      final row = _row(createdAt: created);
      progress.observe([row]);
      clock.advance(const Duration(minutes: 30));
      final touched = _row(createdAt: created, updatedAt: clock.now.subtract(const Duration(minutes: 2)));
      expect(progress.isMaking(touched), isTrue);
    });

    test('clock behind the row: updated_at 3 h in the future goes stale by first-seen time alone', () {
      final row = _row(updatedAt: clock.now.add(const Duration(hours: 3)));
      progress.observe([row]);
      expect(progress.isMaking(row), isTrue);
      clock.advance(const Duration(minutes: 19));
      expect(progress.isMaking(row), isTrue);
      clock.advance(const Duration(minutes: 2));
      expect(progress.isMaking(row), isFalse);
    });

    test('isWatching is true only while some observed row is still being made', () {
      expect(progress.isWatching, isFalse);
      final row = _row(createdAt: clock.now.subtract(const Duration(minutes: 3)));
      progress.observe([row]);
      expect(progress.isWatching, isTrue);
      clock.advance(const Duration(minutes: 21));
      expect(progress.isWatching, isFalse);
      // A fresh change makes it count again.
      progress.observe([_row(createdAt: row.createdAt, updatedAt: clock.now)]);
      expect(progress.isWatching, isTrue);
    });

    test('a row first seen now is not stale however old it is', () {
      final row = _row(createdAt: clock.now.subtract(const Duration(days: 2)));
      expect(progress.isMaking(row), isTrue);
    });

    test('complete rows and rows with a model are not being made', () {
      expect(progress.isMaking(_row(status: 'complete', modelUrl: 'https://x.test/a.glb')), isFalse);
      expect(progress.isMaking(_row(status: 'pending')), isFalse);
      expect(progress.isMaking(_row(modelUrl: 'https://x.test/a.glb')), isFalse);
      expect(progress.isMaking(_row(localModelPath: '/models/a1.glb')), isFalse);
      expect(progress.isMaking(_row(modelUrl: '')), isTrue);
    });

    test('ids that are no longer processing are forgotten', () {
      final row = _row();
      progress.observe([row]);
      expect(progress.isWatching, isTrue);
      clock.advance(const Duration(minutes: 30));
      progress.observe([_row(status: 'complete', modelUrl: 'https://x.test/a.glb')]);
      expect(progress.isWatching, isFalse);
      // Back in processing later: the wait starts again.
      progress.observe([row]);
      expect(progress.isMaking(_row(createdAt: DateTime.utc(2026, 1, 1))), isTrue);
    });
  });

  group('viewerModelSource', () {
    test('the local copy wins, then the live link, else nothing', () {
      expect(viewerModelSource(localSource: 'data:x', row: _row(modelUrl: 'https://x.test/a.glb')), 'data:x');
      expect(viewerModelSource(localSource: null, row: _row(modelUrl: 'https://x.test/a.glb')), 'https://x.test/a.glb');
      expect(viewerModelSource(localSource: null, row: _row()), '');
      expect(viewerModelSource(localSource: '', row: _row(modelUrl: '')), '');
    });
  });

  group('artifact card', () {
    late List<http.Request> tripoRequests;

    setUp(() async {
      SharedPreferences.setMockInitialValues({});
      tripoRequests = [];
      TripoService.useForTesting(TripoService(
        apiKey: 'test-key',
        client: MockClient((request) async {
          tripoRequests.add(request);
          return http.Response(jsonEncode({'code': 0, 'data': {}}), 200);
        }),
      ));
    });

    tearDown(() async {
      TripoService.useForTesting(null);
      await LanguageService.instance.setLocale(const Locale('ru'));
    });

    Future<void> pumpScreen(WidgetTester tester, _Source source) async {
      tester.view.physicalSize = const Size(800, 3000);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: source)));
      await tester.pump();
      await tester.pump();
    }

    Future<void> emit(WidgetTester tester, _Source source, List<ArtifactModel> rows) async {
      source.controller.add(rows);
      await tester.pump();
      await tester.pump();
    }

    for (final lang in ['en', 'ru']) {
      testWidgets('processing row then its model arrives ($lang)', (tester) async {
        await LanguageService.instance.setLocale(Locale(lang));
        final making = lang == 'en' ? '3D MODEL IN PROGRESS' : '3D-МОДЕЛЬ ГОТОВИТСЯ';
        final ready = lang == 'en' ? '3D MODEL ' : '3D МОДЕЛЬ ';
        final create = lang == 'en' ? 'CREATE 3D' : 'СОЗДАТЬ 3D';
        final source = _Source([]);
        await pumpScreen(tester, source);

        await emit(tester, source, [_row()]);
        expect(find.text(making), findsOneWidget);
        expect(find.byType(CircularProgressIndicator), findsOneWidget);
        expect(find.text(create), findsNothing);
        expect(find.text(ready), findsNothing);

        // Tapping it opens the viewer in its waiting state, no Tripo call.
        await tester.tap(find.text(making));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 400));
        expect(find.byType(ModelViewerScreen), findsOneWidget);
        expect(
          find.text(lang == 'en'
              ? 'The scanner is making the 3D model. It appears here by itself.'
              : 'Сканер создаёт 3D-модель. Она появится здесь сама.'),
          findsOneWidget,
        );
        expect(find.byIcon(Icons.download_rounded), findsNothing);
        expect(tripoRequests, isEmpty);

        await tester.tap(find.byIcon(Icons.arrow_back_ios_new_rounded));
        await tester.pump();
        await tester.pump(const Duration(milliseconds: 400));

        // The scanner finished the row.
        await emit(tester, source, [_row(status: 'complete', modelUrl: 'https://x.test/a.glb')]);
        expect(find.text(ready), findsOneWidget);
        expect(find.text(making), findsNothing);
        expect(find.text(create), findsNothing);
        expect(tripoRequests, isEmpty);

        await tester.pumpWidget(const SizedBox());
      });
    }

    testWidgets('a row created hours ago by the device clock but just seen is still in progress', (tester) async {
      await LanguageService.instance.setLocale(const Locale('en'));
      final source = _Source([]);
      await pumpScreen(tester, source);
      final old = _row(createdAt: DateTime.now().subtract(const Duration(hours: 5)));
      await emit(tester, source, [old]);
      expect(find.text('3D MODEL IN PROGRESS'), findsOneWidget);
      expect(find.text('CREATE 3D'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a stale processing row behaves as before: CREATE 3D, or 3D MODEL with a task', (tester) async {
      await LanguageService.instance.setLocale(const Locale('en'));
      final clock = _Clock();
      final source = _Source([]);
      tester.view.physicalSize = const Size(800, 3000);
      tester.view.devicePixelRatio = 1.0;
      addTearDown(tester.view.reset);
      await tester.pumpWidget(MaterialApp(
        home: ArtifactsScreen(
          artifactsSource: source,
          modelProgress: ModelProgress(clock: clock.call),
        ),
      ));
      await tester.pump();
      final created = clock.now.subtract(const Duration(minutes: 2));
      await emit(tester, source, [_row(createdAt: created)]);
      expect(find.text('3D MODEL IN PROGRESS'), findsOneWidget);

      clock.advance(const Duration(minutes: 21));
      await emit(tester, source, [_row(createdAt: created)]);
      expect(find.text('3D MODEL IN PROGRESS'), findsNothing);
      expect(find.text('CREATE 3D'), findsOneWidget);

      await emit(tester, source, [_row(createdAt: created, tripoTaskId: 'task-1')]);
      expect(find.text('CREATE 3D'), findsNothing);
      expect(find.text('3D MODEL '), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a processing row with a Tripo task is still "in progress" and starts nothing', (tester) async {
      await LanguageService.instance.setLocale(const Locale('en'));
      final source = _Source([]);
      await pumpScreen(tester, source);
      await emit(tester, source, [_row(tripoTaskId: 'task-9')]);
      expect(find.text('3D MODEL IN PROGRESS'), findsOneWidget);
      await tester.tap(find.text('3D MODEL IN PROGRESS'));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 400));
      expect(find.byIcon(Icons.download_rounded), findsNothing);
      expect(tripoRequests, isEmpty);
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('model viewer follows the live row', () {
    setUp(() async {
      SharedPreferences.setMockInitialValues({});
      await LanguageService.instance.setLocale(const Locale('en'));
    });
    tearDown(() => LanguageService.instance.setLocale(const Locale('ru')));

    testWidgets('the waiting text turns into the model when the live row gets a link', (tester) async {
      final progress = ModelProgress();
      final live = ValueNotifier<ArtifactModel>(_row());
      final shown = <String>[];
      await tester.pumpWidget(MaterialApp(
        home: ModelViewerScreen(
          artifact: _row(),
          liveArtifact: live,
          isModelBeingMade: progress.isMaking,
          modelBuilder: (src, alt) {
            shown.add(src);
            return Text('MODEL $src');
          },
        ),
      ));
      await tester.pump();
      const waiting = 'The scanner is making the 3D model. It appears here by itself.';
      expect(find.text(waiting), findsOneWidget);
      expect(find.text('Model source is missing'), findsNothing);
      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.byIcon(Icons.download_rounded), findsNothing);
      expect(shown, isEmpty);

      live.value = _row(status: 'complete', modelUrl: 'https://x.test/a.glb');
      await tester.pump();
      expect(find.text(waiting), findsNothing);
      expect(find.text('MODEL https://x.test/a.glb'), findsOneWidget);
      expect(shown, ['https://x.test/a.glb']);

      await tester.pumpWidget(const SizedBox());
      // The listener is gone with the screen.
      live.value = _row(modelUrl: 'https://x.test/b.glb');
    });
  });
}
