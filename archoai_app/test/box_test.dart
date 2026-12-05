import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/dashboard/box_tab.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:archoai_app/widgets/app_logo.dart';
import 'package:archoai_app/widgets/fan_control_card.dart';
import 'package:archoai_app/widgets/metric_card.dart';
import 'package:archoai_app/widgets/status_badge.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

// A fresh report: an old updated_at shows the ESP32 as offline.
final _nowMs = DateTime.now().millisecondsSinceEpoch;
final _fanState = {'fan_on': true, 'fan_power': 60, 'mode': 'auto', 'updated_at': _nowMs};

class _FakeReadings implements BoxReadingsSource {
  _FakeReadings(this.rows, {this.error});
  List<BoxReading> rows;
  Object? error;
  int calls = 0;

  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async {
    calls++;
    if (error != null) throw error!;
    return rows;
  }
}

class _HangingReadings implements BoxReadingsSource {
  int calls = 0;

  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) {
    calls++;
    return Completer<List<BoxReading>>().future;
  }
}

class _FakeSpike implements SpikeDataSource {
  _FakeSpike(this.rows);
  final List<SensorData> rows;

  @override
  Future<SensorData?> latest() async => rows.isEmpty ? null : rows.last;

  @override
  Future<List<SensorData>> history({int hours = 24}) async => rows;

  @override
  Stream<List<Map<String, dynamic>>> stream() => const Stream.empty();
}

List<BoxReading> _readings() => [
      BoxReading(temperature: 22.0, humidity: 50.0, createdAt: DateTime(2026, 12, 1, 10)),
      BoxReading(temperature: 23.4, humidity: 55.0, createdAt: DateTime(2026, 12, 1, 10, 0, 5)),
    ];

MockClient _firebase() => MockClient((req) async {
      if (req.method == 'PATCH') return http.Response(req.body, 200);
      return http.Response(jsonEncode({'state': _fanState}), 200);
    });

/// The cards have sparklines, so the fan controls sit below an 800x600 screen.
void _tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

void main() {
  group('Box models', () {
    test('empty Firebase means fans off, auto mode, full power when switched on', () {
      final snap = FanSnapshot.fromJson(null);
      expect(snap.state.fanOn, isFalse);
      expect(snap.state.mode, FanMode.auto);
      expect(snap.control.mode, FanMode.auto);
      expect(snap.control.enabled, isTrue);
      expect(snap.control.power, 100);
    });

    test('reads the fan state written by the ESP32', () {
      final s = FanState.fromJson(_fanState);
      expect(s.fanOn, isTrue);
      expect(s.fanPower, 60);
      expect(s.mode, FanMode.auto);
      expect(s.updatedAt, DateTime.fromMillisecondsSinceEpoch(_nowMs));
    });

    test('tolerates strings, numbers as bools and out-of-range power', () {
      final s = FanState.fromJson({'fan_on': 1, 'fan_power': 250});
      expect(s.fanOn, isTrue);
      expect(s.fanPower, 100);

      final c = FanControl.fromJson({'mode': 'MANUAL', 'enabled': 'off', 'power': -5});
      expect(c.mode, FanMode.manual);
      expect(c.enabled, isFalse);
      expect(c.power, 0);
      expect(FanControl.fromJson({'mode': 'turbo'}).mode, FanMode.auto);
    });

    test('control serialises to the names the ESP32 reads', () {
      const c = FanControl(mode: FanMode.manual, enabled: false, power: 40);
      expect(c.toJson(), {'mode': 'manual', 'enabled': false, 'power': 40});
    });

    test('a box_data row parses, a broken one is skipped', () {
      final r = BoxReading.fromJson({
        'id': 7,
        'temperature': 21.5,
        'humidity': '48',
        'created_at': '2026-12-03T08:00:00+00:00',
      });
      expect(r, isNotNull);
      expect(r!.id, 7);
      expect(r.temperature, 21.5);
      expect(r.humidity, 48);
      expect(BoxReading.fromJson({'temperature': null, 'humidity': 40, 'created_at': '2026-12-03'}), isNull);
      expect(BoxReading.fromJson({'temperature': 20, 'humidity': 40, 'created_at': 'yesterday'}), isNull);
    });
  });

  group('BoxService (Firebase fans)', () {
    test('reads /box.json and patches /box/control.json', () async {
      final requests = <http.Request>[];
      final client = MockClient((req) async {
        requests.add(req);
        if (req.method == 'GET') return http.Response(jsonEncode({'state': _fanState}), 200);
        return http.Response(req.body, 200);
      });
      final service = BoxService(databaseUrl: 'https://db.example/', client: client);

      final snap = await service.fetch();
      expect(snap.state.fanPower, 60);
      expect(requests.first.url.toString(), 'https://db.example/box.json');

      await service.setControl(const FanControl(mode: FanMode.manual, enabled: true, power: 30));
      expect(requests.last.method, 'PATCH');
      expect(requests.last.url.toString(), 'https://db.example/box/control.json');
      expect(jsonDecode(requests.last.body), {'mode': 'manual', 'enabled': true, 'power': 30});
    });

    test('uses the default database and adds the auth token when set', () {
      final service = BoxService.fromEnv(const {'FIREBASE_DB_AUTH': 'tok'});
      expect(service.baseUrl, defaultFirebaseDbUrl);
      expect(service.authToken, 'tok');
    });

    test('explains a rules rejection', () async {
      final service = BoxService(client: MockClient((_) async => http.Response('{"error":"Permission denied"}', 401)));
      expect(
        service.fetch(),
        throwsA(isA<BoxServiceException>().having((e) => e.message, 'message', contains('правила'))),
      );
    });
  });

  group('stale Box readings (contract-10)', () {
    final now = DateTime(2026, 12, 5, 12, 0);

    test('a reading older than a minute is stale, a fresh or future one is not', () {
      expect(boxReadingIsStale(now.subtract(const Duration(seconds: 59)), now: now), isFalse);
      expect(boxReadingIsStale(now.subtract(const Duration(seconds: 61)), now: now), isTrue);
      expect(boxReadingIsStale(now.add(const Duration(minutes: 3)), now: now), isFalse);
    });

    test('the label says how old the reading is, in the SPIKE wording', () {
      expect(boxStaleLabel(now.subtract(const Duration(seconds: 5)), now: now), isNull);
      expect(boxStaleLabel(now.subtract(const Duration(minutes: 10)), now: now),
          'Нет свежих данных. Обновлено 10 мин назад');
      expect(boxStaleLabel(DateTime(2026, 12, 5, 8, 30), now: now), 'Нет свежих данных. Обновлено в 08:30');
      expect(boxStaleLabel(DateTime(2026, 12, 4, 21, 15), now: now), 'Нет свежих данных. Обновлено 04.12 в 21:15');
    });

    Widget host(List<BoxReading> rows) => MaterialApp(
          home: Scaffold(body: BoxTab(service: BoxService(client: _firebase()), readings: _FakeReadings(rows))),
        );

    testWidgets('a reading from yesterday is dimmed and marked, a fresh one is not', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(host([
        BoxReading(temperature: 21.0, humidity: 40.0, createdAt: DateTime.now().subtract(const Duration(days: 1))),
      ]));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('Нет свежих данных'), findsOneWidget);
      expect(tester.widget<Opacity>(find.byType(Opacity).first).opacity, lessThan(1.0));
      await tester.pumpWidget(const SizedBox());

      await tester.pumpWidget(host([BoxReading(temperature: 21.0, humidity: 40.0, createdAt: DateTime.now())]));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('Нет свежих данных'), findsNothing);
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('empty Box tab (contract-8)', () {
    test('the hint names the server the phone is on', () {
      expect(boxServerHint(null), 'Данные Box хранятся на сервере, к которому подключена коробка');
      expect(boxServerHint('192.168.1.61'), contains('192.168.1.61'));
    });

    testWidgets('no readings explains where they are kept', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(MaterialApp(
        home: Scaffold(body: BoxTab(service: BoxService(client: _firebase()), readings: _FakeReadings(const []))),
      ));
      await tester.pump();
      await tester.pump();
      expect(find.text('Нет данных с ESP32 (Box)'), findsOneWidget);
      expect(find.textContaining('Данные Box хранятся на сервере'), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });
  });

  group('BoxTab', () {
    Widget host(BoxService service, BoxReadingsSource readings) =>
        MaterialApp(home: Scaffold(body: BoxTab(service: service, readings: readings)));

    testWidgets('shows only air temperature and humidity from Supabase, and the fans', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(host(BoxService(client: _firebase()), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      expect(find.byType(MetricCard), findsNWidgets(2));
      expect(find.text('ТЕМПЕРАТУРА ВОЗДУХА'), findsOneWidget);
      expect(find.text('ВЛАЖНОСТЬ ВОЗДУХА'), findsOneWidget);
      expect(find.text('23.4'), findsOneWidget, reason: 'the newest reading');
      expect(find.text('55.0'), findsOneWidget);
      expect(find.text('Работают · 60%'), findsOneWidget);
      expect(find.byType(StatusBadge), findsNothing);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a Supabase failure keeps the fan card', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(host(
        BoxService(client: _firebase()),
        _FakeReadings(const [], error: Exception('server down')),
      ));
      await tester.pump();
      await tester.pump();

      expect(find.byType(MetricCard), findsNothing);
      expect(find.textContaining('Нет связи с сервером данных'), findsOneWidget);
      expect(find.text('Работают · 60%'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a Firebase failure keeps the readings', (tester) async {
      _tallScreen(tester);
      final firebase = MockClient((_) async => http.Response('{"error":"Permission denied"}', 401));
      await tester.pumpWidget(host(BoxService(client: firebase), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      expect(find.byType(MetricCard), findsNWidgets(2));
      expect(find.textContaining('Нет связи с Firebase'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('no readings yet shows a hint and the fan controls', (tester) async {
      _tallScreen(tester);
      final firebase = MockClient((_) async => http.Response('null', 200));
      await tester.pumpWidget(host(BoxService(client: firebase), _FakeReadings(const [])));
      await tester.pump();
      await tester.pump();

      expect(find.text('Нет данных с ESP32 (Box)'), findsOneWidget);
      // Empty Firebase: the ESP32 never reported.
      expect(find.text('ESP32 не на связи'), findsOneWidget);
      expect(find.byKey(const Key('fan-auto')), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('turning auto off starts manual from the real fan state, the switch then turns them off',
        (tester) async {
      _tallScreen(tester);
      Map<String, dynamic> control = {'mode': 'auto', 'enabled': true, 'power': 100};
      final writes = <Map<String, dynamic>>[];
      final client = MockClient((req) async {
        if (req.method == 'PATCH') {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          writes.add(body);
          control = body;
          return http.Response(req.body, 200);
        }
        return http.Response(jsonEncode({'state': _fanState, 'control': control}), 200);
      });
      await tester.pumpWidget(host(BoxService(client: client), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      expect(find.byKey(const Key('fan-enabled')), findsNothing);
      await tester.ensureVisible(find.byKey(const Key('fan-auto')));
      await tester.tap(find.byKey(const Key('fan-auto')));
      await tester.pump();
      await tester.pump();
      expect(writes.last, {'mode': 'manual', 'enabled': true, 'power': 60});

      await tester.ensureVisible(find.byKey(const Key('fan-enabled')));
      await tester.tap(find.byKey(const Key('fan-enabled')));
      await tester.pump();
      await tester.pump();
      expect(writes.last, {'mode': 'manual', 'enabled': false, 'power': 60});

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a poll that started during a write does not bring the old mode back', (tester) async {
      _tallScreen(tester);
      final patch = Completer<http.Response>();
      final pendingGets = <Completer<http.Response>>[];
      var gets = 0;
      final autoBody = jsonEncode({'state': _fanState, 'control': {'mode': 'auto'}});
      final client = MockClient((req) {
        if (req.method == 'PATCH') return patch.future;
        gets++;
        if (gets == 1) return Future.value(http.Response(autoBody, 200));
        final c = Completer<http.Response>();
        pendingGets.add(c);
        return c.future;
      });
      await tester.pumpWidget(host(BoxService(client: client), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      await tester.ensureVisible(find.byKey(const Key('fan-auto')));
      await tester.tap(find.byKey(const Key('fan-auto')));
      await tester.pump();
      expect(find.byKey(const Key('fan-enabled')), findsOneWidget);

      // Next poll starts while the PATCH is still running.
      await tester.pump(const Duration(seconds: 3));
      expect(pendingGets, hasLength(1));

      patch.complete(http.Response('{}', 200));
      await tester.pump();
      pendingGets.single.complete(http.Response(autoBody, 200));
      await tester.pump();
      await tester.pump();

      expect(find.byKey(const Key('fan-enabled')), findsOneWidget, reason: 'manual mode must stay on screen');

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('only one write at a time: slider and switches are locked during a write', (tester) async {
      _tallScreen(tester);
      final patch = Completer<http.Response>();
      var patches = 0;
      final body = jsonEncode({
        'state': _fanState,
        'control': {'mode': 'manual', 'enabled': true, 'power': 50},
      });
      final client = MockClient((req) {
        if (req.method == 'PATCH') {
          patches++;
          return patch.future;
        }
        return Future.value(http.Response(body, 200));
      });
      await tester.pumpWidget(host(BoxService(client: client), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      await tester.ensureVisible(find.byKey(const Key('fan-enabled')));
      await tester.tap(find.byKey(const Key('fan-enabled')));
      await tester.pump();
      expect(patches, 1);

      final slider = tester.widget<Slider>(find.byKey(const Key('fan-power')));
      expect(slider.onChanged, isNull);
      await tester.tap(find.byKey(const Key('fan-auto')));
      await tester.pump();
      expect(patches, 1);

      patch.complete(http.Response('{}', 200));
      await tester.pump();
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('the fan card waits for the first Firebase answer', (tester) async {
      _tallScreen(tester);
      final firstGet = Completer<http.Response>();
      final client = MockClient((req) => firstGet.future);
      await tester.pumpWidget(host(BoxService(client: client), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();

      expect(find.byType(MetricCard), findsNWidgets(2), reason: 'readings already arrived');
      expect(find.byKey(const Key('fan-auto')), findsNothing, reason: 'no command before the real state is known');

      firstGet.complete(http.Response(jsonEncode({'state': _fanState}), 200));
      await tester.pump();
      await tester.pump();
      expect(find.byKey(const Key('fan-auto')), findsOneWidget);
      expect(find.text('Работают · 60%'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a first Firebase answer that is an error shows no fan card yet', (tester) async {
      _tallScreen(tester);
      var gets = 0;
      final client = MockClient((_) async {
        gets++;
        if (gets == 1) return http.Response('{"error":"Permission denied"}', 401);
        return http.Response(jsonEncode({'state': _fanState}), 200);
      });
      await tester.pumpWidget(host(BoxService(client: client), _FakeReadings(_readings())));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('Нет связи с Firebase'), findsOneWidget);
      expect(find.byKey(const Key('fan-auto')), findsNothing);

      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      expect(find.byKey(const Key('fan-auto')), findsOneWidget);
      expect(find.textContaining('Нет связи с Firebase'), findsNothing);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a failed refresh keeps the last readings and says so', (tester) async {
      _tallScreen(tester);
      final readings = _FakeReadings(_readings());
      await tester.pumpWidget(host(BoxService(client: _firebase()), readings));
      await tester.pump();
      await tester.pump();
      expect(find.textContaining('Нет связи с сервером данных'), findsNothing);

      readings.error = Exception('server down');
      await tester.pump(const Duration(seconds: 3));
      await tester.pump();
      expect(find.text('23.4'), findsOneWidget);
      expect(find.textContaining('Нет связи с сервером данных'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a hung readings request times out and polling goes on', (tester) async {
      _tallScreen(tester);
      final hang = _HangingReadings();
      await tester.pumpWidget(host(BoxService(client: _firebase()), hang));
      await tester.pump();
      await tester.pump(const Duration(seconds: 11));
      await tester.pump();
      expect(find.textContaining('Нет связи с сервером данных'), findsOneWidget);
      final calls = hang.calls;
      await tester.pump(const Duration(seconds: 3));
      expect(hang.calls, greaterThan(calls));

      await tester.pumpWidget(const SizedBox());
      // Let the timeout of the request still in flight run out.
      await tester.pump(const Duration(seconds: 11));
    });
  });

  group('DashboardScreen', () {
    List<SensorData> spikeRows() => [
          for (var i = 0; i < 3; i++)
            SensorData(
              id: i,
              temperature: 21.0 + i,
              humidity: 45.0,
              airQuality: 300,
              airPpm: 650,
              soilMoisture: 41.0,
              soilTemperature: 18.5,
              createdAt: DateTime.now().subtract(Duration(minutes: 30 - i)),
            ),
        ];

    testWidgets('SPIKE shows all five readings and no status labels', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(MaterialApp(
        home: DashboardScreen(
          spikeData: _FakeSpike(spikeRows()),
          boxService: BoxService(client: _firebase()),
          boxReadings: _FakeReadings(_readings()),
        ),
      ));
      await tester.pump();
      await tester.pump();

      for (final title in ['ТЕМПЕРАТУРА ВОЗДУХА', 'ВЛАЖНОСТЬ ВОЗДУХА', 'КАЧЕСТВО ВОЗДУХА']) {
        expect(find.text(title), findsOneWidget, reason: title);
      }
      await tester.scrollUntilVisible(find.text('18.5'), 200, scrollable: find.byType(Scrollable).first);
      expect(find.text('41.0'), findsOneWidget, reason: 'soil moisture');
      expect(find.text('18.5'), findsOneWidget, reason: 'soil temperature');

      for (final gone in [
        'LIVE',
        'НЕ В СЕТИ',
        'Условия хранения',
        'Статус устройства',
        'WARNING',
        'CRITICAL',
        'Критично',
        'Внимание',
      ]) {
        expect(find.text(gone), findsNothing, reason: gone);
      }
      expect(find.byType(StatusBadge), findsNothing);
      expect(find.byType(AppLogo), findsOneWidget);
      expect(find.text('ARCHO AI'), findsNothing, reason: 'the logo image loads');

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('polls the Box sources only while BOX is selected', (tester) async {
      _tallScreen(tester);
      var gets = 0;
      final firebase = MockClient((_) async {
        gets++;
        return http.Response(jsonEncode({'state': _fanState}), 200);
      });
      final readings = _FakeReadings(_readings());
      await tester.pumpWidget(MaterialApp(
        home: DashboardScreen(
          spikeData: _FakeSpike(spikeRows()),
          boxService: BoxService(client: firebase),
          boxReadings: readings,
        ),
      ));
      await tester.pump(const Duration(seconds: 5));
      expect(gets, 0);
      expect(readings.calls, 0);

      await tester.tap(find.byKey(const Key('dashboard-tab-box')));
      await tester.pump();
      await tester.pump();
      expect(gets, greaterThan(0));
      expect(readings.calls, greaterThan(0));
      expect(find.text('Работают · 60%'), findsOneWidget);
      expect(find.text('23.4'), findsOneWidget);

      await tester.tap(find.byKey(const Key('dashboard-tab-spike')));
      await tester.pump();
      final firebaseCalls = gets;
      final readingCalls = readings.calls;
      await tester.pump(const Duration(seconds: 10));
      expect(gets, firebaseCalls);
      expect(readings.calls, readingCalls);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('BOX does not poll while another bottom-bar tab is shown', (tester) async {
      _tallScreen(tester);
      var gets = 0;
      final firebase = MockClient((_) async {
        gets++;
        return http.Response(jsonEncode({'state': _fanState}), 200);
      });
      final readings = _FakeReadings(_readings());
      Widget app(bool visible) => MaterialApp(
            home: DashboardScreen(
              visible: visible,
              spikeData: _FakeSpike(spikeRows()),
              boxService: BoxService(client: firebase),
              boxReadings: readings,
            ),
          );
      await tester.pumpWidget(app(true));
      await tester.tap(find.byKey(const Key('dashboard-tab-box')));
      await tester.pump();
      await tester.pump();
      expect(gets, greaterThan(0));

      await tester.pumpWidget(app(false));
      await tester.pump();
      final firebaseCalls = gets;
      final readingCalls = readings.calls;
      await tester.pump(const Duration(seconds: 10));
      expect(gets, firebaseCalls);
      expect(readings.calls, readingCalls);

      await tester.pumpWidget(app(true));
      await tester.pump();
      await tester.pump();
      expect(gets, greaterThan(firebaseCalls), reason: 'polling resumes when the dashboard is back');

      await tester.pumpWidget(const SizedBox());
    });
  });

  group('FanControlCard: is the ESP32 online', () {
    final now = DateTime(2026, 12, 4, 17, 6);
    Widget card(FanState state, FanControl control) => MaterialApp(
          home: Scaffold(
            body: SingleChildScrollView(
              child: FanControlCard(state: state, control: control, onChanged: (_) {}, clock: () => now),
            ),
          ),
        );
    String status(WidgetTester tester) => tester.widget<Text>(find.byKey(const Key('fan-esp-status'))).data!;

    testWidgets('a report older than 20 s: offline, with the last state and time', (tester) async {
      final old = FanState(fanOn: true, fanPower: 100, mode: FanMode.auto, updatedAt: now.subtract(const Duration(seconds: 75)));
      await tester.pumpWidget(card(old, const FanControl(mode: FanMode.manual, enabled: false, power: 0)));

      expect(find.text('ESP32 не на связи'), findsOneWidget);
      expect(find.textContaining('Работают'), findsNothing);
      expect(status(tester), contains('17:04:45'));
      expect(status(tester), contains('авто, 100%'));
    });

    testWidgets('never reported: offline', (tester) async {
      await tester.pumpWidget(card(const FanState(fanOn: false, fanPower: 0, mode: FanMode.auto), const FanControl()));
      expect(find.text('ESP32 не на связи'), findsOneWidget);
      expect(status(tester), contains('ни разу'));
    });

    testWidgets('fresh report, command not taken yet: waiting', (tester) async {
      final fresh = FanState(fanOn: true, fanPower: 100, mode: FanMode.auto, updatedAt: now.subtract(const Duration(seconds: 4)));
      await tester.pumpWidget(card(fresh, const FanControl(mode: FanMode.manual, enabled: false, power: 0)));

      expect(find.text('Работают · 100%'), findsOneWidget);
      expect(status(tester), contains('ждём, пока ESP32 примет команду'));
    });

    testWidgets('fresh report matching the command: plain mode line', (tester) async {
      final fresh = FanState(fanOn: false, fanPower: 0, mode: FanMode.manual, updatedAt: now.subtract(const Duration(seconds: 4)));
      await tester.pumpWidget(card(fresh, const FanControl(mode: FanMode.manual, enabled: false, power: 0)));

      expect(find.text('Выключены'), findsWidgets);
      expect(status(tester), 'Режим ESP32: ручной');
    });
  });
}
