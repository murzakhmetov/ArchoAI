// English mode must be complete: with the language set to English no screen may
// show a Russian text, and the Russian texts must stay as they were.
//
// Every screen is pumped with the existing fakes and seams (no network). The
// only Cyrillic that may show in English mode is data from the database.
import 'dart:convert';
import 'dart:io';

import 'package:archoai_app/config/localization.dart';
import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/screens/main_shell.dart';
import 'package:archoai_app/screens/profile/profile_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/services/language_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

final _cyrillic = RegExp(r'[Ѐ-ӿ]');

/// Every text on screen that has a Cyrillic letter in it.
List<String> _russianTexts(WidgetTester tester) => [
      for (final w in tester.widgetList<RichText>(find.byType(RichText)))
        if (_cyrillic.hasMatch(w.text.toPlainText())) w.text.toPlainText(),
    ];

void _expectNoRussian(WidgetTester tester, String where) {
  expect(_russianTexts(tester), isEmpty, reason: 'Russian text on screen in English mode: $where');
}

class _Spike implements SpikeDataSource {
  _Spike(this.rows, {this.fail = false});
  final List<SensorData> rows;
  final bool fail;

  @override
  Future<SensorData?> latest() async => rows.isEmpty ? null : rows.last;

  @override
  Future<List<SensorData>> history({int hours = 24}) async {
    if (fail) throw Exception('server not reachable');
    return rows;
  }

  @override
  Stream<List<Map<String, dynamic>>> stream() => const Stream.empty();
}

class _BoxReadings implements BoxReadingsSource {
  _BoxReadings(this.rows, {this.fail = false});
  final List<BoxReading> rows;
  final bool fail;

  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async {
    if (fail) throw Exception('server down');
    return rows;
  }
}

class _Artifacts implements ArtifactsSource {
  _Artifacts(this.list, {this.fail = false});
  final List<ArtifactModel> list;
  final bool fail;

  @override
  Future<List<ArtifactModel>> load() async {
    if (fail) throw Exception('server not reachable');
    return list;
  }

  @override
  Stream<List<ArtifactModel>> stream() => const Stream.empty();
}

SensorData _reading(DateTime at) => SensorData(
      id: 1,
      temperature: 21.5,
      humidity: 45.0,
      airQuality: 300,
      airPpm: 650,
      soilMoisture: 41.0,
      soilTemperature: 18.5,
      createdAt: at,
    );

List<BoxReading> _boxRows(DateTime at) => [
      BoxReading(temperature: 22.0, humidity: 50.0, createdAt: at.subtract(const Duration(seconds: 5))),
      BoxReading(temperature: 23.4, humidity: 55.0, createdAt: at),
    ];

/// Firebase answer: the fans' state (fresh unless [stateAgeSeconds] says
/// otherwise) and the command the app last wrote.
MockClient _firebase({int stateAgeSeconds = 0, String mode = 'auto', int status = 200, bool controlManual = false}) =>
    MockClient((req) async {
      if (status != 200) return http.Response('{}', status);
      if (req.method == 'PATCH') return http.Response(req.body, 200);
      final updated = DateTime.now().millisecondsSinceEpoch - stateAgeSeconds * 1000;
      return http.Response(
        jsonEncode({
          'state': {'fan_on': true, 'fan_power': 60, 'mode': mode, 'updated_at': updated},
          if (controlManual) 'control': {'mode': 'manual', 'enabled': true, 'power': 60},
        }),
        200,
      );
    });

ArtifactModel _artifact({String? modelUrl}) => ArtifactModel(
      id: 'a1',
      name: 'Amphora',
      imagePath: 'https://example.test/a1.jpg',
      modelUrl: modelUrl,
      photoUrls: const ['https://example.test/0.jpg', 'https://example.test/60.jpg'],
      createdAt: DateTime.utc(2026, 12, 1),
      type: 'Ceramics',
      material: 'Clay',
      era: '6th Century BC',
      purpose: 'Storage',
      condition: 'Good',
      crackPercentage: 3.5,
      lengthMm: 120,
      widthMm: 95,
      heightMm: 110,
    );

void _tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

Widget _dashboard({
  required SpikeDataSource spike,
  BoxReadingsSource? box,
  MockClient? firebase,
}) =>
    MaterialApp(
      home: DashboardScreen(
        spikeData: spike,
        boxService: BoxService(client: firebase ?? _firebase()),
        boxReadings: box ?? _BoxReadings(_boxRows(DateTime.now())),
      ),
    );

Future<void> _settle(WidgetTester tester) async {
  await tester.pump();
  await tester.pump();
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    // The profile and the chat tab read the signed-in user and the data from
    // the Supabase client; the server is a fake that answers with empty lists.
    await Supabase.initialize(
      url: 'http://pi.test:54321',
      publishableKey: 'sb_publishable_test',
      httpClient: MockClient((_) async => http.Response('[]', 200)),
      authOptions: const FlutterAuthClientOptions(
        localStorage: EmptyLocalStorage(),
        detectSessionInUri: false,
        autoRefreshToken: false,
      ),
    );
  });

  tearDownAll(() => Supabase.instance.dispose());

  setUp(() async {
    SharedPreferences.setMockInitialValues({});
    await LanguageService.instance.setLocale(const Locale('en'));
  });

  tearDown(() async {
    await LanguageService.instance.setLocale(const Locale('ru'));
  });

  group('English mode, SPIKE tab', () {
    testWidgets('fresh readings', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(spike: _Spike([_reading(DateTime.now())])));
      await _settle(tester);

      expect(find.text('AIR TEMPERATURE'), findsOneWidget);
      expect(find.text('Just now'), findsOneWidget);
      expect(find.text('MICROCLIMATE SUMMARY'), findsOneWidget);
      expect(find.text('Data points (24h)'), findsOneWidget);
      _expectNoRussian(tester, 'SPIKE, fresh');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('an old reading says it is old', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(spike: _Spike([_reading(DateTime.now().subtract(const Duration(days: 3)))])));
      await _settle(tester);

      expect(find.textContaining('No fresh data. Updated '), findsOneWidget);
      _expectNoRussian(tester, 'SPIKE, old reading');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('no readings, and a failed load', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(spike: _Spike(const [])));
      await _settle(tester);
      expect(find.text('No sensor data'), findsOneWidget);
      expect(find.text('Connect an ArchoAI device'), findsOneWidget);
      _expectNoRussian(tester, 'SPIKE, empty');
      await tester.pumpWidget(const SizedBox());

      await tester.pumpWidget(_dashboard(spike: _Spike(const [], fail: true)));
      await _settle(tester);
      expect(find.text('Could not load the data'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);
      _expectNoRussian(tester, 'SPIKE, failed load');
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('English mode, BOX tab', () {
    Future<void> openBox(WidgetTester tester) async {
      await tester.tap(find.byKey(const Key('dashboard-tab-box')));
      await _settle(tester);
    }

    testWidgets('fresh readings and fans on auto', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(spike: _Spike([_reading(DateTime.now())])));
      await openBox(tester);

      expect(find.text('FANS'), findsOneWidget);
      expect(find.text('Running · 60%'), findsOneWidget);
      expect(find.text('Auto mode'), findsOneWidget);
      _expectNoRussian(tester, 'BOX, auto');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('manual mode shows the power slider', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(
        spike: _Spike([_reading(DateTime.now())]),
        firebase: _firebase(mode: 'manual', controlManual: true),
      ));
      await openBox(tester);

      expect(find.text('Power'), findsOneWidget);
      expect(find.text('ESP32 mode: manual'), findsOneWidget);
      _expectNoRussian(tester, 'BOX, manual');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('an offline ESP32 and an old reading', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(
        spike: _Spike([_reading(DateTime.now())]),
        box: _BoxReadings(_boxRows(DateTime.now().subtract(const Duration(days: 1)))),
        firebase: _firebase(stateAgeSeconds: 300),
      ));
      await openBox(tester);

      expect(find.text('ESP32 is offline'), findsOneWidget);
      expect(find.textContaining('Last reply at '), findsOneWidget);
      expect(find.textContaining('No fresh data. Updated '), findsOneWidget);
      _expectNoRussian(tester, 'BOX, offline');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('no readings yet, with the server hint', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(spike: _Spike([_reading(DateTime.now())]), box: _BoxReadings(const [])));
      await openBox(tester);

      expect(find.text('No data from the ESP32 (Box)'), findsOneWidget);
      expect(find.text('Box data is stored on the server the box is connected to'), findsOneWidget);
      _expectNoRussian(tester, 'BOX, no readings');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('both sources failing show English banners', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(_dashboard(
        spike: _Spike([_reading(DateTime.now())]),
        box: _BoxReadings(const [], fail: true),
        firebase: _firebase(status: 500),
      ));
      await openBox(tester);

      expect(find.textContaining('No connection to the data server'), findsOneWidget);
      expect(find.textContaining('No connection to Firebase: Firebase: HTTP 500 (read)'), findsOneWidget);
      _expectNoRussian(tester, 'BOX, errors');
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('English mode, artifacts', () {
    Future<void> pumpArtifacts(WidgetTester tester, ArtifactsSource source) async {
      _tallScreen(tester);
      await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: source)));
      await _settle(tester);
    }

    testWidgets('a card with a photo and a card with a 3D model', (tester) async {
      await pumpArtifacts(tester, _Artifacts([_artifact(), _artifact(modelUrl: 'https://example.test/a1.glb')]));

      expect(find.text('ARTIFACTS'), findsOneWidget);
      expect(find.text('PHOTO '), findsNWidgets(2));
      expect(find.text('CREATE 3D'), findsOneWidget);
      expect(find.text('3D MODEL '), findsOneWidget);
      expect(find.text('Angles: 2'), findsNWidgets(2));
      expect(find.text('120 × 95 × 110 mm'), findsNWidgets(2));
      _expectNoRussian(tester, 'artifact cards');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a card without a photo', (tester) async {
      await pumpArtifacts(
        tester,
        _Artifacts([ArtifactModel(id: 'a2', name: 'Coin', imagePath: '', createdAt: DateTime.utc(2026, 12, 1))]),
      );

      expect(find.text('ADD PHOTO'), findsOneWidget);
      _expectNoRussian(tester, 'artifact without a photo');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('an empty server', (tester) async {
      await pumpArtifacts(tester, _Artifacts(const []));

      expect(find.textContaining('There are no artifacts on this server yet.'), findsOneWidget);
      _expectNoRussian(tester, 'empty artifacts');
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a failed load: the message, the retry button and the snackbar', (tester) async {
      await pumpArtifacts(tester, _Artifacts(const [], fail: true));

      expect(find.text('Could not load the artifacts'), findsOneWidget);
      expect(find.text('Retry'), findsOneWidget);
      expect(find.textContaining('Load error: '), findsOneWidget, reason: 'the snackbar');
      _expectNoRussian(tester, 'artifacts load error');
      await tester.pump(const Duration(seconds: 10));
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('the add-artifact chooser', (tester) async {
      await pumpArtifacts(tester, _Artifacts(const []));
      await tester.tap(find.byType(FloatingActionButton));
      await tester.pumpAndSettle();

      expect(find.text('New Artifact'), findsOneWidget);
      expect(find.text('Camera'), findsOneWidget);
      expect(find.text('Gallery'), findsOneWidget);
      _expectNoRussian(tester, 'photo chooser');
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('English mode, profile and the whole shell', () {
    testWidgets('the profile screen and its sign-out question', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(const MaterialApp(home: ProfileScreen()));
      await _settle(tester);

      expect(find.text('Sensor alerts'), findsOneWidget);
      expect(find.text('Data protection'), findsOneWidget);
      expect(find.text('Unknown'), findsOneWidget, reason: 'no user signed in');
      _expectNoRussian(tester, 'profile');

      await tester.tap(find.text('SIGN OUT'));
      await tester.pumpAndSettle();
      expect(find.text('Are you sure you want to sign out?'), findsOneWidget);
      _expectNoRussian(tester, 'sign-out dialog');
      await tester.pumpWidget(const SizedBox());
    });

    Widget shell() => MaterialApp(
          home: MainShell(
            spikeData: _Spike([_reading(DateTime.now())]),
            boxService: BoxService(client: _firebase()),
            boxReadings: _BoxReadings(_boxRows(DateTime.now())),
            artifactsSource: _Artifacts([_artifact()]),
          ),
        );

    testWidgets('English navigation labels, and no Russian on any of the four tabs', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(shell());
      await _settle(tester);

      // The bar is the last thing in the tree (the dashboard header says DASHBOARD too).
      for (final label in ['DASHBOARD', 'ARTIFACTS', 'AI', 'PROFILE']) {
        expect(find.text(label), findsWidgets, reason: label);
      }
      for (final label in ['DASHBOARD', 'ARTIFACTS', 'AI', 'PROFILE']) {
        await tester.tap(find.text(label).last);
        await _settle(tester);
        _expectNoRussian(tester, 'shell, tab $label');
      }
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('switching the language in the profile changes every tab at once', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(shell());
      await _settle(tester);

      await tester.tap(find.text('PROFILE').last);
      await _settle(tester);
      // The language row shows the current language; a tap switches it.
      await tester.tap(find.text('English'));
      await _settle(tester);

      expect(LanguageService.instance.isRussian, isTrue);
      for (final label in ['ДАШБОРД', 'АРТЕФАКТЫ', 'ИИ', 'ПРОФИЛЬ']) {
        expect(find.text(label), findsWidgets, reason: label);
      }
      expect(find.text('Русский'), findsOneWidget);
      // The other tabs were built in English and must follow without a restart.
      await tester.tap(find.text('АРТЕФАКТЫ').last);
      await _settle(tester);
      expect(find.text('ФОТО '), findsOneWidget);
      expect(find.text('PHOTO '), findsNothing);
      await tester.tap(find.text('ДАШБОРД').last);
      await _settle(tester);
      expect(find.text('СВОДКА ПО МИКРОКЛИМАТУ'), findsOneWidget);
      expect(find.text('MICROCLIMATE SUMMARY'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('the texts themselves', () {
    final localization = File('lib/config/localization.dart').readAsStringSync();

    test('the English class has no Cyrillic letter at all', () {
      final start = localization.indexOf('class EnStrings');
      final end = localization.indexOf('class S {');
      expect(start, greaterThan(0));
      expect(end, greaterThan(start));
      final lines = localization.substring(start, end).split('\n');
      final bad = [for (final line in lines) if (_cyrillic.hasMatch(line)) line.trim()];
      expect(bad, isEmpty);
    });

    test('Russian and English have the same members (a missing one would not compile)', () {
      // Spot checks of the new strings in both languages, with the values the tests above rely on.
      final ru = RuStrings();
      final en = EnStrings();
      expect(ru.navAi, 'ИИ');
      expect(en.navAi, 'AI');
      expect(ru.fansRunning(80), 'Работают · 80%');
      expect(en.fansRunning(80), 'Running · 80%');
      expect(ru.photoButton, 'ФОТО ');
      expect(ru.model3dButton, '3D МОДЕЛЬ ');
      expect(ru.updatedOnAt('04.12', '21:15'), 'Обновлено 04.12 в 21:15');
      expect(en.updatedOnAt('04.12', '21:15'), 'Updated 04.12 at 21:15');
      expect(ru.firebaseTimeout(8, 'read'), 'Firebase не ответил за 8 с (read)');
      expect(en.firebaseTimeout(8, 'read'), 'Firebase did not answer in 8 s (read)');
    });

    test('no screen or service keeps a Russian text of its own', () {
      // Only localization.dart may hold Russian user-visible texts. The one
      // allowed exception is the name of the Russian language in the
      // language row of the profile.
      const allowed = {'lib/screens/profile/profile_screen.dart': ["'Русский'"]};
      final offenders = <String>[];
      for (final entity in Directory('lib').listSync(recursive: true)) {
        if (entity is! File || !entity.path.endsWith('.dart')) continue;
        final path = entity.path.replaceAll(r'\', '/');
        if (path == 'lib/config/localization.dart') continue;
        for (final (i, line) in entity.readAsLinesSync().indexed) {
          // Drop a trailing comment ("//" that is not part of "https://").
          final code = line.replaceFirst(RegExp(r'(?<!:)//.*$'), '');
          if (!_cyrillic.hasMatch(code)) continue;
          if ((allowed[path] ?? const []).any(code.contains)) continue;
          offenders.add('$path:${i + 1}: ${line.trim()}');
        }
      }
      expect(offenders, isEmpty);
    });
  });
}
