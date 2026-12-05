// The SPIKE tab with a fake data source (no Supabase, no network):
// - a failed first load is retried by itself, with growing pauses (app-6);
// - air_ppm = null is shown as a dash, not as the raw ADC value (contract-6);
// - too few readings give an honest "not enough data" state (app-1);
// - realtime rows keep a 24-hour window, not a 200-row one (app-7).
import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:archoai_app/widgets/metric_card.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class _Spike implements SpikeDataSource {
  _Spike(this.rows, {List<SensorData>? history}) : historyRows = history ?? rows;

  final List<SensorData> rows;
  final List<SensorData> historyRows;

  /// While true, history() fails as a server that cannot be reached.
  bool down = false;

  int latestCalls = 0;
  int historyCalls = 0;
  final List<StreamController<List<Map<String, dynamic>>>> streams = [];

  @override
  Future<SensorData?> latest() async {
    latestCalls++;
    return rows.isEmpty ? null : rows.last;
  }

  @override
  Future<List<SensorData>> history({int hours = 24}) async {
    historyCalls++;
    if (down) throw Exception('server not reachable');
    return historyRows;
  }

  @override
  Stream<List<Map<String, dynamic>>> stream() {
    final controller = StreamController<List<Map<String, dynamic>>>();
    streams.add(controller);
    return controller.stream;
  }
}

class _NoBoxReadings implements BoxReadingsSource {
  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async => const [];
}

SensorData _reading(int id, DateTime at, {double? airPpm = 650, double airQuality = 300}) => SensorData(
      id: id,
      temperature: 21.0 + id % 3,
      humidity: 45.0,
      airQuality: airQuality,
      airPpm: airPpm,
      soilMoisture: 41.0,
      soilTemperature: 18.5,
      createdAt: at,
    );

Widget _dashboard(SpikeDataSource spike) => MaterialApp(
      home: DashboardScreen(
        spikeData: spike,
        boxService: BoxService(client: MockClient((_) async => http.Response(jsonEncode(null), 200))),
        boxReadings: _NoBoxReadings(),
      ),
    );

void _tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

/// The value next to "Точек данных (24ч)" in the summary card.
String _pointCount(WidgetTester tester) {
  final row = find.ancestor(of: find.text('Точек данных (24ч)'), matching: find.byType(Row)).first;
  return tester.widgetList<Text>(find.descendant(of: row, matching: find.byType(Text))).last.data!;
}

void main() {
  group('a failed first load (app-6)', () {
    testWidgets('is retried by itself: readings and realtime come back without a tap', (tester) async {
      _tallScreen(tester);
      final now = DateTime.now();
      final spike = _Spike([for (var i = 0; i < 3; i++) _reading(i, now.subtract(Duration(minutes: 3 - i)))])
        ..down = true;
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      expect(find.text('Ошибка загрузки данных'), findsOneWidget);
      expect(spike.streams, isEmpty);

      // The server answers again; nobody taps "Повторить".
      spike.down = false;
      await tester.pump(const Duration(seconds: 6));
      await tester.pump();

      expect(find.text('Ошибка загрузки данных'), findsNothing);
      expect(find.text('ТЕМПЕРАТУРА ВОЗДУХА'), findsOneWidget);
      expect(spike.streams, hasLength(1), reason: 'the realtime stream starts after the load');

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a server that stays down is asked again with growing pauses, not in a loop', (tester) async {
      _tallScreen(tester);
      final spike = _Spike([_reading(1, DateTime.now())])..down = true;
      await tester.pumpWidget(_dashboard(spike));
      for (var i = 0; i < 300; i++) {
        await tester.pump(const Duration(seconds: 1));
      }

      // 5 minutes: at 0, 5, 15, 35, 75, 135, 195 and 255 s.
      expect(spike.historyCalls, inInclusiveRange(4, 10));
      expect(find.text('Ошибка загрузки данных'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
      // Nothing may fire after the screen is gone.
      final calls = spike.historyCalls;
      await tester.pump(const Duration(minutes: 5));
      expect(spike.historyCalls, calls);
    });
  });

  testWidgets('air quality without a ppm value shows a dash, not the raw ADC value (contract-6)', (tester) async {
    _tallScreen(tester);
    final now = DateTime.now();
    final spike = _Spike([
      for (var i = 0; i < 3; i++) _reading(i, now.subtract(Duration(minutes: 3 - i)), airPpm: null, airQuality: 3500),
    ]);
    await tester.pumpWidget(_dashboard(spike));
    await tester.pump();
    await tester.pump();

    expect(find.text('КАЧЕСТВО ВОЗДУХА'), findsOneWidget);
    expect(find.text('3500'), findsNothing);
    expect(find.text('--'), findsOneWidget, reason: 'only the air quality card has no value');

    await tester.pumpWidget(const SizedBox());
  });

  group('too few readings (app-1)', () {
    testWidgets('one reading in 24 h: the detail screen says so instead of drawing a chart', (tester) async {
      _tallScreen(tester);
      final spike = _Spike([_reading(1, DateTime.now().subtract(const Duration(minutes: 1)))]);
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      await tester.pump();

      await tester.tap(find.text('ТЕМПЕРАТУРА ВОЗДУХА'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));

      expect(find.text('Мало данных для графика'), findsOneWidget);
      expect(find.byType(LineChart), findsNothing);

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('no reading in the last 24 h: tapping a card says so', (tester) async {
      _tallScreen(tester);
      final old = _reading(1, DateTime.now().subtract(const Duration(days: 3)));
      final spike = _Spike([old], history: const []);
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      await tester.pump();

      await tester.tap(find.text('ТЕМПЕРАТУРА ВОЗДУХА'));
      await tester.pump();

      expect(find.text('Нет показаний за последние 24 часа'), findsOneWidget);

      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10)); // let the snack bar timer run out
    });
  });

  group('realtime rows and the 24-hour window (app-7)', () {
    Future<void> emitNewRow(WidgetTester tester, _Spike spike, int id) async {
      spike.streams.single.add([
        _reading(id, DateTime.now()).toJson()..['id'] = id,
      ]);
      await tester.pump();
    }

    testWidgets('a realtime row is added to a long history, no row is dropped for a 200-row cap', (tester) async {
      _tallScreen(tester);
      final now = DateTime.now();
      final rows = [for (var i = 0; i < 500; i++) _reading(i, now.subtract(Duration(seconds: 6 * (500 - i))))];
      final spike = _Spike(rows);
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      await tester.pump();
      expect(_pointCount(tester), '500');

      await emitNewRow(tester, spike, 10000);

      expect(_pointCount(tester), '501');
      // The card's sparkline: the newest 20 readings, the new one last.
      final card = tester.widgetList<MetricCard>(find.byType(MetricCard)).firstWhere((c) => c.title == 'Температура воздуха');
      expect(card.sparklineData, [
        for (var id = 481; id < 500; id++) 21.0 + id % 3,
        21.0 + 10000 % 3,
      ]);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('a reading that has aged out of the 24 hours is dropped', (tester) async {
      _tallScreen(tester);
      final now = DateTime.now();
      // The screen has been open for a while: its oldest row is now 25 h old.
      final rows = [
        _reading(1, now.subtract(const Duration(hours: 25))),
        _reading(2, now.subtract(const Duration(hours: 1))),
        _reading(3, now.subtract(const Duration(seconds: 30))),
      ];
      final spike = _Spike(rows);
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      await tester.pump();

      await emitNewRow(tester, spike, 4);

      expect(_pointCount(tester), '3');
      await tester.pumpWidget(const SizedBox());
    });
  });

  // app-16: the Supabase stream builder keeps every row it has seen, so the
  // screen opens a fresh stream every 30 minutes and closes the old one.
  group('a long-open realtime stream (app-16)', () {
    testWidgets('is replaced by a fresh one every 30 minutes, history and live updates stay', (tester) async {
      _tallScreen(tester);
      final now = DateTime.now();
      final rows = [for (var i = 0; i < 5; i++) _reading(i, now.subtract(Duration(minutes: 5 - i)))];
      final spike = _Spike(rows);
      await tester.pumpWidget(_dashboard(spike));
      await tester.pump();
      await tester.pump();
      expect(spike.streams, hasLength(1));
      expect(spike.streams.first.hasListener, isTrue);

      for (var i = 0; i < 29; i++) {
        await tester.pump(const Duration(minutes: 1));
      }
      expect(spike.streams, hasLength(1), reason: 'not before 30 minutes');

      for (var i = 0; i < 2; i++) {
        await tester.pump(const Duration(minutes: 1));
      }
      expect(spike.streams, hasLength(2));
      expect(spike.streams.first.hasListener, isFalse, reason: 'the old stream is cancelled');
      expect(spike.streams.last.hasListener, isTrue);
      expect(_pointCount(tester), '5', reason: 'the history is the screen\'s own');

      // A row on the new stream still arrives.
      spike.streams.last.add([_reading(99, DateTime.now()).toJson()..['id'] = 99]);
      await tester.pump();
      await tester.pump();
      expect(_pointCount(tester), '6');

      await tester.pumpWidget(const SizedBox());
      final count = spike.streams.length;
      await tester.pump(const Duration(hours: 2));
      expect(spike.streams, hasLength(count), reason: 'nothing runs after the screen is gone');
    });
  });
}
