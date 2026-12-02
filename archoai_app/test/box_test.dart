import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/dashboard/box_tab.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/widgets/metric_card.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

const _telemetry = {
  'temperature': 23.4,
  'humidity': 55.0,
  'fan_on': true,
  'fan_power': 60,
  'mode': 'auto',
  'updated_at': 1764000000000,
};

void main() {
  group('BoxTelemetry / FanControl parsing', () {
    test('empty database means no readings, fans off, auto mode', () {
      final snap = BoxSnapshot.fromJson(null);
      expect(snap.telemetry.hasReadings, isFalse);
      expect(snap.telemetry.fanOn, isFalse);
      expect(snap.control.mode, FanMode.auto);
      expect(snap.control.enabled, isTrue);
      expect(snap.control.power, 100);
    });

    test('reads telemetry written by the ESP32', () {
      final t = BoxTelemetry.fromJson(_telemetry);
      expect(t.temperature, 23.4);
      expect(t.humidity, 55.0);
      expect(t.fanOn, isTrue);
      expect(t.fanPower, 60);
      expect(t.mode, FanMode.auto);
      expect(t.updatedAt, DateTime.fromMillisecondsSinceEpoch(1764000000000));
    });

    test('tolerates strings, numbers as bools and out-of-range power', () {
      final t = BoxTelemetry.fromJson({'temperature': '21.5', 'humidity': 40, 'fan_on': 1, 'fan_power': 250});
      expect(t.temperature, 21.5);
      expect(t.fanOn, isTrue);
      expect(t.fanPower, 100);

      final c = FanControl.fromJson({'mode': 'MANUAL', 'enabled': 'off', 'power': -5});
      expect(c.mode, FanMode.manual);
      expect(c.enabled, isFalse);
      expect(c.power, 0);
    });

    test('unknown mode falls back to auto', () {
      expect(FanControl.fromJson({'mode': 'turbo'}).mode, FanMode.auto);
    });

    test('control serialises to the names the ESP32 reads', () {
      const c = FanControl(mode: FanMode.manual, enabled: false, power: 40);
      expect(c.toJson(), {'mode': 'manual', 'enabled': false, 'power': 40});
    });
  });

  group('appendBoxReading', () {
    test('skips empty telemetry and repeated timestamps', () {
      var h = appendBoxReading(const [], const BoxTelemetry());
      expect(h, isEmpty);

      final t = BoxTelemetry.fromJson(_telemetry);
      h = appendBoxReading(h, t);
      h = appendBoxReading(h, t);
      expect(h, hasLength(1));
      expect(h.single.temperature, 23.4);
    });

    test('keeps at most 200 points', () {
      var h = <SensorData>[];
      for (var i = 0; i < 210; i++) {
        h = appendBoxReading(h, BoxTelemetry(temperature: 20, humidity: 50, updatedAt: DateTime(2026, 1, 1, 0, 0, i)));
      }
      expect(h, hasLength(200));
      expect(h.last.createdAt, DateTime(2026, 1, 1, 0, 0, 209));
    });
  });

  group('BoxService', () {
    test('reads /box.json and patches /box/control.json', () async {
      final requests = <http.Request>[];
      final client = MockClient((req) async {
        requests.add(req);
        if (req.method == 'GET') {
          return http.Response(jsonEncode({'telemetry': _telemetry}), 200);
        }
        return http.Response(req.body, 200);
      });
      final service = BoxService(databaseUrl: 'https://db.example/', client: client);

      final snap = await service.fetch();
      expect(snap.telemetry.fanPower, 60);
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

  group('BoxTab', () {
    Widget host(BoxService service) =>
        MaterialApp(home: Scaffold(body: BoxTab(service: service)));

    testWidgets('shows air temperature, humidity and the real fan state', (tester) async {
      final client = MockClient((_) async => http.Response(jsonEncode({'telemetry': _telemetry}), 200));
      await tester.pumpWidget(host(BoxService(client: client)));
      await tester.pump();
      await tester.pump();

      expect(find.byType(MetricCard), findsNWidgets(2));
      expect(find.text('23.4'), findsOneWidget);
      expect(find.text('55.0'), findsOneWidget);
      expect(find.text('Работают · 60%'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('turning auto off writes manual mode, then the fan switch writes enabled=false',
        (tester) async {
      Map<String, dynamic> control = {'mode': 'auto', 'enabled': true, 'power': 100};
      final writes = <Map<String, dynamic>>[];
      final client = MockClient((req) async {
        if (req.method == 'PATCH') {
          final body = jsonDecode(req.body) as Map<String, dynamic>;
          writes.add(body);
          control = body;
          return http.Response(req.body, 200);
        }
        return http.Response(jsonEncode({'telemetry': _telemetry, 'control': control}), 200);
      });
      await tester.pumpWidget(host(BoxService(client: client)));
      await tester.pump();
      await tester.pump();

      expect(find.byKey(const Key('fan-enabled')), findsNothing);
      await tester.tap(find.byKey(const Key('fan-auto')));
      await tester.pump();
      await tester.pump();
      // Manual starts from the real fan state: on, 60 %.
      expect(writes.last, {'mode': 'manual', 'enabled': true, 'power': 60});

      await tester.ensureVisible(find.byKey(const Key('fan-enabled')));
      await tester.tap(find.byKey(const Key('fan-enabled')));
      await tester.pump();
      await tester.pump();
      expect(writes.last, {'mode': 'manual', 'enabled': false, 'power': 60});

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('empty database shows a hint and the fan controls', (tester) async {
      final client = MockClient((_) async => http.Response('null', 200));
      await tester.pumpWidget(host(BoxService(client: client)));
      await tester.pump();
      await tester.pump();

      expect(find.text('Нет данных с ESP32 (Box)'), findsOneWidget);
      expect(find.text('Выключены'), findsOneWidget);
      expect(find.byKey(const Key('fan-auto')), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
    });
    testWidgets('a poll that started during a write does not bring the old mode back', (tester) async {
      final patch = Completer<http.Response>();
      final pendingGets = <Completer<http.Response>>[];
      var gets = 0;
      final autoBody = jsonEncode({'telemetry': _telemetry, 'control': {'mode': 'auto'}});
      final client = MockClient((req) {
        if (req.method == 'PATCH') return patch.future;
        gets++;
        if (gets == 1) return Future.value(http.Response(autoBody, 200));
        final c = Completer<http.Response>();
        pendingGets.add(c);
        return c.future;
      });
      await tester.pumpWidget(host(BoxService(client: client)));
      await tester.pump();
      await tester.pump();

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
      final patch = Completer<http.Response>();
      var patches = 0;
      final body = jsonEncode({
        'telemetry': _telemetry,
        'control': {'mode': 'manual', 'enabled': true, 'power': 50},
      });
      final client = MockClient((req) {
        if (req.method == 'PATCH') {
          patches++;
          return patch.future;
        }
        return Future.value(http.Response(body, 200));
      });
      await tester.pumpWidget(host(BoxService(client: client)));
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
  });

  group('DashboardScreen with the Box tab', () {
    testWidgets('polls Firebase only while BOX is selected', (tester) async {
      var gets = 0;
      final client = MockClient((_) async {
        gets++;
        return http.Response(jsonEncode({'telemetry': _telemetry}), 200);
      });
      await tester.pumpWidget(MaterialApp(home: DashboardScreen(boxService: BoxService(client: client))));
      await tester.pump(const Duration(seconds: 5));
      expect(gets, 0);

      await tester.tap(find.byKey(const Key('dashboard-tab-box')));
      await tester.pump();
      await tester.pump();
      expect(gets, greaterThan(0));
      expect(find.text('ТЕМПЕРАТУРА ВОЗДУХА'), findsOneWidget);
      expect(find.text('Работают · 60%'), findsOneWidget);

      await tester.tap(find.byKey(const Key('dashboard-tab-spike')));
      await tester.pump();
      final afterLeaving = gets;
      await tester.pump(const Duration(seconds: 10));
      expect(gets, afterLeaving);

      await tester.pumpWidget(const SizedBox());
    });
  });
}
