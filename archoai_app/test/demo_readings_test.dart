// While a device sends nothing, the SPIKE and BOX tabs show example values
// (DemoReadings) under a quiet "Example values" line instead of an empty tab;
// lab builds (--dart-define=HIDE_DEMO_LABEL=true) leave the line out. CI runs
// this file both ways. The values look like a
// real room's: inside the safe ranges, NORMAL, drifting slowly. They come from
// the clock alone, so nothing is ever written anywhere, and real readings end
// the example values at once.
import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/demo_readings.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/models/sensor_metric.dart';
import 'package:archoai_app/screens/dashboard/box_tab.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:archoai_app/widgets/demo_badge.dart' show kHideDemoLabel;
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _Spike implements SpikeDataSource {
  _Spike(this.rows, {this.fails = false});
  final List<SensorData> rows;
  final bool fails;

  @override
  Future<SensorData?> latest() async {
    if (fails) throw Exception('server down');
    return rows.isEmpty ? null : rows.last;
  }

  @override
  Future<List<SensorData>> history({int hours = 24}) async => rows;

  @override
  Stream<List<Map<String, dynamic>>> stream() => const Stream.empty();
}

class _Box implements BoxReadingsSource {
  _Box(this.rows);
  final List<BoxReading> rows;

  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async => rows;
}

SensorData _real(DateTime at) => SensorData(
      id: 1,
      temperature: 27.3,
      humidity: 33.0,
      airQuality: 300,
      airPpm: 880,
      soilMoisture: 12.5,
      soilTemperature: 8.5,
      createdAt: at,
    );

Future<void> _pumpDashboard(WidgetTester tester, SpikeDataSource spike) async {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  // A fresh Box reading: only the SPIKE tab may show example values here.
  final box = _Box([BoxReading(temperature: 24.0, humidity: 52.0, createdAt: DateTime.now())]);
  await tester.pumpWidget(MaterialApp(home: DashboardScreen(spikeData: spike, boxReadings: box)));
  await tester.pump();
  await tester.pump();
}

Future<void> _pumpBox(WidgetTester tester, List<BoxReading> rows) async {
  tester.view.physicalSize = const Size(800, 2000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(home: Scaffold(body: BoxTab(readings: _Box(rows)))));
  await tester.pump();
  await tester.pump();
}

/// The example value of this minute or the one before (the minute may turn
/// between building the screen and this check) is on the screen.
void _expectShown(String Function(DateTime minute) text) {
  final now = DateTime.now();
  final options = {text(now), text(now.subtract(DemoReadings.step))};
  expect(options.any((t) => find.text(t).evaluate().isNotEmpty), isTrue, reason: 'one of $options');
}

const _spikeExamples = Key('spike-example-readings');
const _boxExamples = Key('box-example-readings');

/// The example values are labelled with [text], or in a lab build carry no
/// label of any kind.
void _expectLabel(String text) {
  if (!kHideDemoLabel) {
    expect(find.text(text), findsOneWidget);
    return;
  }
  for (final label in ['Пример значений', 'Example values']) {
    expect(find.textContaining(label), findsNothing, reason: 'lab build: $label');
  }
}

/// Never an "updated ..." line over example values: they were not received.
void _expectNoUpdateLine() {
  for (final text in ['Только что', 'Обновлено', 'Нет свежих данных']) {
    expect(find.textContaining(text), findsNothing, reason: text);
  }
}

void main() {
  setUp(() => DemoReadings.enabled = true);

  test('the build mode is the one asked for (CI runs this file both ways)', () {
    expect(kHideDemoLabel, const bool.fromEnvironment('EXPECT_LAB_BUILD'));
  });

  group('the example values look like a real room', () {
    // Two days, every minute.
    final start = DateTime.utc(2026, 12, 9);
    final times = [for (var i = 0; i < 2 * 24 * 60; i++) start.add(Duration(minutes: i))];

    test('every SPIKE value is inside its safe range and NORMAL', () {
      for (final t in times) {
        final d = DemoReadings.spikeAt(t);
        for (final metric in SensorMetric.values) {
          final value = metric.valueOf(d)!;
          expect(value, inInclusiveRange(metric.safeMin, metric.safeMax), reason: '${metric.name} at $t');
          expect(metric.statusOf(d), 'NORMAL', reason: '${metric.name} at $t');
        }
        expect(d.airPpm!, greaterThanOrEqualTo(400), reason: 'outdoor air is about 420 ppm');
      }
    });

    test('the values drift: small steps from minute to minute, but they do change over the day', () {
      SensorData? before;
      final temperatures = <double>{};
      for (final t in times) {
        final d = DemoReadings.spikeAt(t);
        temperatures.add(d.temperature);
        if (before != null) {
          expect((d.temperature - before.temperature).abs(), lessThanOrEqualTo(0.3), reason: '$t');
          expect((d.humidity - before.humidity).abs(), lessThanOrEqualTo(2), reason: '$t');
          expect((d.airPpm! - before.airPpm!).abs(), lessThanOrEqualTo(40), reason: '$t');
          expect((d.soilMoisture! - before.soilMoisture!).abs(), lessThanOrEqualTo(0.3), reason: '$t');
        }
        before = d;
      }
      expect(temperatures.length, greaterThan(10), reason: 'a flat line does not look like a sensor');
    });

    test('the Box stays in a plausible range too', () {
      for (final t in times) {
        final r = DemoReadings.boxAt(t);
        expect(r.temperature, inInclusiveRange(21, 24));
        expect(r.humidity, inInclusiveRange(44, 51));
      }
    });

    test('the same minute always gives the same values, and the history ends with it', () {
      final now = DateTime.utc(2026, 12, 9, 14, 37, 42);
      final a = DemoReadings.spikeAt(now);
      final b = DemoReadings.spikeAt(now.add(const Duration(seconds: 10)));
      expect([a.temperature, a.humidity, a.airPpm, a.soilMoisture], [b.temperature, b.humidity, b.airPpm, b.soilMoisture]);
      final history = DemoReadings.spikeHistory(now);
      expect(history, hasLength(24 * 60));
      expect(history.last.createdAt, DateTime.utc(2026, 12, 9, 14, 37));
      expect(history.last.temperature, a.temperature);
      for (var i = 1; i < history.length; i++) {
        expect(history[i].createdAt.difference(history[i - 1].createdAt), DemoReadings.step);
      }
      final box = DemoReadings.boxHistory(now, count: 20);
      expect(box, hasLength(20));
      expect(box.last.createdAt, DateTime.utc(2026, 12, 9, 14, 37));
    });
  });

  group('SPIKE tab', () {
    testWidgets('no reading at all: example values, said so in the status line', (tester) async {
      await _pumpDashboard(tester, _Spike(const []));
      expect(find.byKey(_spikeExamples), findsOneWidget);
      _expectLabel('Пример значений · SPIKE не передаёт данные');
      _expectNoUpdateLine();
      expect(find.text('Нет данных с датчиков'), findsNothing);
      expect(find.text('--'), findsNothing, reason: 'every card has a value');
      _expectShown((t) => DemoReadings.spikeAt(t).temperature.toStringAsFixed(1));
      _expectShown((t) => DemoReadings.spikeAt(t).airPpm!.toStringAsFixed(0));
      expect(find.text('1440'), findsOneWidget, reason: 'a day of example readings, one per minute');
    });

    testWidgets('a reading older than two minutes: example values, not the old ones dimmed', (tester) async {
      await _pumpDashboard(tester, _Spike([_real(DateTime.now().subtract(const Duration(minutes: 10)))]));
      expect(find.byKey(_spikeExamples), findsOneWidget);
      _expectLabel('Пример значений · SPIKE не передаёт данные');
      _expectNoUpdateLine();
      expect(find.text('27.3'), findsNothing);
      final opacities = tester.widgetList<Opacity>(find.byType(Opacity)).map((o) => o.opacity);
      expect(opacities.every((o) => o == 1.0), isTrue, reason: 'example values are not dimmed');
    });

    testWidgets('the server cannot be read: example values instead of the error', (tester) async {
      await _pumpDashboard(tester, _Spike(const [], fails: true));
      expect(find.byKey(_spikeExamples), findsOneWidget);
      _expectLabel('Пример значений · SPIKE не передаёт данные');
      expect(find.text('--'), findsNothing);
    });

    testWidgets('a fresh real reading is shown as it is, without the example line', (tester) async {
      await _pumpDashboard(tester, _Spike([_real(DateTime.now().subtract(const Duration(seconds: 6)))]));
      expect(find.byKey(_spikeExamples), findsNothing);
      expect(find.byKey(const Key('demo-badge')), findsNothing);
      expect(find.text('Только что'), findsOneWidget);
      expect(find.text('27.3'), findsOneWidget);
      expect(find.text('880'), findsOneWidget);
    });

    testWidgets('the detail screen of an example metric says so too, and draws the day', (tester) async {
      await _pumpDashboard(tester, _Spike(const []));
      await tester.tap(find.text('ТЕМПЕРАТУРА ВОЗДУХА'));
      await tester.pump();
      await tester.pump(const Duration(seconds: 1));
      _expectLabel('Пример значений');
      expect(find.byType(LineChart), findsOneWidget);
      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('switched off: the tab says there is no data, as before', (tester) async {
      DemoReadings.enabled = false;
      await _pumpDashboard(tester, _Spike(const []));
      expect(find.byKey(_spikeExamples), findsNothing);
      expect(find.text('Нет данных с датчиков'), findsOneWidget);
    });
  });

  group('BOX tab', () {
    testWidgets('no reading: example values, said so at the top', (tester) async {
      await _pumpBox(tester, const []);
      expect(find.byKey(_boxExamples), findsOneWidget);
      _expectLabel('Пример значений · Box не передаёт данные');
      expect(find.text('Нет данных с ESP32 (Box)'), findsNothing);
      _expectShown((t) => DemoReadings.boxAt(t).temperature.toStringAsFixed(1));
      _expectShown((t) => DemoReadings.boxAt(t).humidity.toStringAsFixed(1));
    });

    testWidgets('a stale reading: example values', (tester) async {
      await _pumpBox(tester, [
        BoxReading(temperature: 29.9, humidity: 70.1, createdAt: DateTime.now().subtract(const Duration(minutes: 5))),
      ]);
      expect(find.byKey(_boxExamples), findsOneWidget);
      _expectLabel('Пример значений · Box не передаёт данные');
      expect(find.text('29.9'), findsNothing);
    });

    testWidgets('a fresh reading is shown as it is', (tester) async {
      await _pumpBox(tester, [
        BoxReading(temperature: 29.9, humidity: 70.1, createdAt: DateTime.now().subtract(const Duration(seconds: 3))),
      ]);
      expect(find.byKey(_boxExamples), findsNothing);
      expect(find.byKey(const Key('demo-badge')), findsNothing);
      expect(find.text('29.9'), findsOneWidget);
      expect(find.text('70.1'), findsOneWidget);
    });
  });
}
