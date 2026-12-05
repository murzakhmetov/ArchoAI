// The detail chart of one SPIKE reading: x is time, not the list index; the
// axis labels and the header say how much time the data really covers; a day
// of readings is thinned out for drawing (app-7, contract-4); one reading is
// "not enough data" instead of a one-dot chart (app-1); the AI is told the
// real period (contract-4).
import 'dart:convert';

import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/models/sensor_metric.dart';
import 'package:archoai_app/screens/dashboard/metric_detail_screen.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:intl/intl.dart';

SensorData _reading(DateTime at, double temperature, {int id = 0}) =>
    SensorData(id: id, temperature: temperature, humidity: 45, airQuality: 300, airPpm: 500, createdAt: at);

/// Readings every [step], the newest one at [newest], oldest first.
List<SensorData> _series(DateTime newest, int count, Duration step, {double Function(int i)? value}) => [
      for (var i = 0; i < count; i++)
        _reading(newest.subtract(step * (count - 1 - i)), value?.call(i) ?? 21.0 + (i % 7) * 0.1, id: i),
    ];

Future<LineChartData?> _pumpDetail(WidgetTester tester, List<SensorData> history) async {
  // Wide surface: the test font is much wider than a real one.
  tester.view.physicalSize = const Size(1400, 2400);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    home: MetricDetailScreen(metric: SensorMetric.airTemperature, history: history),
  ));
  await tester.pump();
  final charts = find.byType(LineChart);
  return charts.evaluate().isEmpty ? null : tester.widget<LineChart>(charts).data;
}

/// Texts of the bottom axis labels the chart shows.
List<String> _axisLabels(WidgetTester tester) => [
      for (final widget in tester.widgetList<SideTitleWidget>(find.byType(SideTitleWidget)))
        if (widget.meta.axisSide == AxisSide.bottom && widget.child is Text) (widget.child as Text).data ?? '',
    ];

void main() {
  group('time axis', () {
    testWidgets('points are placed by time: a 22 h gap is wider than a 5 min step', (tester) async {
      final now = DateTime.now();
      // The device was off from -23 h to -1 h: 12 readings before, 12 after.
      final history = [
        ..._series(now.subtract(const Duration(hours: 23)), 12, const Duration(minutes: 5)),
        ..._series(now, 12, const Duration(minutes: 5)),
      ];
      final chart = (await _pumpDetail(tester, history))!;
      final xs = chart.lineBarsData.single.spots.map((s) => s.x).toList();

      final step = xs[1] - xs[0];
      final gap = xs[12] - xs[11];
      expect(gap, greaterThan(step * 100), reason: 'x positions: $xs');
    });

    testWidgets('83 minutes of readings are not labelled as 24 hours', (tester) async {
      // What the old query returned for a live ESP32: the newest 1000 rows, 5 s apart.
      await _pumpDetail(tester, _series(DateTime.now(), 1000, const Duration(seconds: 5)));

      final labels = _axisLabels(tester);
      expect(labels, isNot(contains('-24ч')), reason: 'labels: $labels');
      expect(labels, containsAllInOrder(['-1ч', '-30 мин', 'СЕЙЧАС']));
      expect(find.text('ТРЕНД ЗА 1 Ч 23 МИН'), findsOneWidget);
      expect(find.text('ТРЕНД ЗА 24 ЧАСА'), findsNothing);
    });

    testWidgets('a full day is labelled from -18ч to СЕЙЧАС at the real hours', (tester) async {
      final chart = (await _pumpDetail(tester, _series(DateTime.now(), 24 * 60, const Duration(minutes: 1))))!;

      expect(_axisLabels(tester), containsAllInOrder(['-18ч', '-12ч', '-6ч', 'СЕЙЧАС']));
      expect(find.text('ТРЕНД ЗА 24 ЧАСА'), findsOneWidget);
      // x is in minutes before now: the oldest reading is about 24 h old.
      expect(chart.minX, closeTo(-24 * 60, 2));
      expect(chart.maxX, closeTo(0, 1));
    });

    testWidgets('the tooltip shows the local time of the reading', (tester) async {
      final newest = DateTime.now().toUtc();
      final chart = (await _pumpDetail(tester, _series(newest, 4, const Duration(minutes: 10))))!;
      final bar = chart.lineBarsData.single;
      final items = chart.lineTouchData.touchTooltipData.getTooltipItems([LineBarSpot(bar, 0, bar.spots.first)]);

      final oldest = newest.subtract(const Duration(minutes: 30)).toLocal();
      expect(items.single!.children!.single.toPlainText(), DateFormat('HH:mm').format(oldest));
    });
  });

  group('a day of readings', () {
    testWidgets('is drawn with at most 300 points that keep the extremes and the newest reading', (tester) async {
      // Every 6 s for 24 h, with one short spike and one short dip.
      final history = _series(DateTime.now(), 14400, const Duration(seconds: 6), value: (i) {
        if (i == 5000) return 35.0;
        if (i == 9000) return 5.0;
        if (i == 14399) return 23.4;
        return 21.0 + (i % 7) * 0.1;
      });
      final chart = (await _pumpDetail(tester, history))!;
      final ys = chart.lineBarsData.single.spots.map((s) => s.y).toList();

      expect(ys.length, lessThanOrEqualTo(300));
      expect(ys, contains(35.0), reason: 'the spike stays visible');
      expect(ys, contains(5.0), reason: 'the dip stays visible');
      expect(ys.last, 23.4, reason: 'the line ends at the newest reading');
      // Current, peak and lowest still come from every reading.
      expect(find.text('23.4'), findsOneWidget);
      expect(find.text('35.0'), findsOneWidget);
      expect(find.text('5.0'), findsOneWidget);
    });
  });

  testWidgets('one reading is not enough for a chart (app-1)', (tester) async {
    final chart = await _pumpDetail(tester, [_reading(DateTime.now(), 27.3)]);

    expect(chart, isNull);
    expect(find.text('Мало данных для графика'), findsOneWidget);
    expect(find.text('27.3'), findsWidgets, reason: 'the reading itself is still shown');
  });

  testWidgets('the AI is told the period the readings really cover', (tester) async {
    final prompts = <String>[];
    dotenv.testLoad(fileInput: 'GEMINI_API_KEY=test-gemini-key');
    addTearDown(() => dotenv.testLoad(fileInput: ''));
    final gemini = MockClient((request) async {
      final body = jsonDecode(request.body) as Map<String, dynamic>;
      prompts.add(((body['contents'] as List).first['parts'] as List).first['text'] as String);
      return http.Response(
        jsonEncode({
          'candidates': [
            {
              'content': {
                'role': 'model',
                'parts': [
                  {'text': 'ok'},
                ],
              },
              'finishReason': 'STOP',
            },
          ],
        }),
        200,
        headers: {'content-type': 'application/json'},
      );
    });

    await http.runWithClient(() async {
      await _pumpDetail(tester, _series(DateTime.now(), 3, const Duration(minutes: 10)));
      await tester.pump(const Duration(milliseconds: 200));
    }, () => gemini);

    expect(prompts, hasLength(1));
    expect(prompts.single, contains('for the last 20 min (3 readings)'));
    expect(prompts.single, isNot(contains('24 hours')));
    await tester.pumpWidget(const SizedBox());
  });
}
