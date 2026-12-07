// r5-1: the SPIKE tab must not present an old reading as current. A reading
// older than the online window (2 minutes) is dimmed and marked, and one from
// another day names its date. A fresh reading looks as before.
import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

class _Spike implements SpikeDataSource {
  _Spike(this.rows);
  final List<SensorData> rows;

  @override
  Future<SensorData?> latest() async => rows.isEmpty ? null : rows.last;

  @override
  Future<List<SensorData>> history({int hours = 24}) async => rows;

  @override
  Stream<List<Map<String, dynamic>>> stream() => const Stream.empty();
}

class _NoBoxReadings implements BoxReadingsSource {
  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async => const [];
}

SensorData _reading(int id, DateTime at) => SensorData(
      id: id,
      temperature: 22.0,
      humidity: 45.0,
      airQuality: 300,
      airPpm: 650,
      soilMoisture: 41.0,
      soilTemperature: 18.5,
      createdAt: at,
    );

Future<void> _pumpDashboard(WidgetTester tester, List<SensorData> rows) async {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
  await tester.pumpWidget(MaterialApp(
    home: DashboardScreen(
      spikeData: _Spike(rows),
      boxService: BoxService(client: MockClient((_) async => http.Response('null', 200))),
      boxReadings: _NoBoxReadings(),
    ),
  ));
  await tester.pump();
  await tester.pump();
}

/// Opacity of the metric cards: every Opacity above the temperature card.
List<double> _cardOpacities(WidgetTester tester) => tester
    .widgetList<Opacity>(find.ancestor(of: find.text('ТЕМПЕРАТУРА ВОЗДУХА'), matching: find.byType(Opacity)))
    .map((o) => o.opacity)
    .toList();

void main() {
  group('spikeStaleLabel', () {
    final now = DateTime(2026, 12, 5, 12, 0);

    test('online (under 2 minutes) gives no label, the 6 s post interval never trips it', () {
      expect(spikeStaleLabel(now.subtract(const Duration(seconds: 6)), now: now), isNull);
      expect(spikeStaleLabel(now.subtract(const Duration(minutes: 1, seconds: 59)), now: now), isNull);
    });

    test('older than 2 minutes: says so, with minutes, the time or the date', () {
      expect(spikeStaleLabel(now.subtract(const Duration(minutes: 3)), now: now), 'Нет свежих данных. Обновлено 3 мин назад');
      expect(spikeStaleLabel(DateTime(2026, 12, 5, 8, 30), now: now), 'Нет свежих данных. Обновлено в 08:30');
      expect(spikeStaleLabel(DateTime(2026, 12, 2, 17, 53), now: now), 'Нет свежих данных. Обновлено 02.12 в 17:53');
    });

    test('a reading far ahead of the clock is not called "-5 min ago"', () {
      final label = spikeStaleLabel(now.add(const Duration(days: 1)), now: now)!;
      expect(label, isNot(contains('-')));
      expect(label, contains('Нет свежих данных'));
    });
  });

  testWidgets('a reading from three days ago names the date and dims the cards', (tester) async {
    final old = DateTime.now().subtract(const Duration(days: 3));
    await _pumpDashboard(tester, [_reading(1, old)]);

    final day = '${old.day.toString().padLeft(2, '0')}.${old.month.toString().padLeft(2, '0')}';
    expect(find.textContaining('Нет свежих данных. Обновлено $day в'), findsOneWidget);
    expect(find.text('ТЕМПЕРАТУРА ВОЗДУХА'), findsOneWidget);
    expect(_cardOpacities(tester), isNotEmpty);
    expect(_cardOpacities(tester).every((o) => o < 1.0), isTrue);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a reading from five minutes ago is dimmed and marked too', (tester) async {
    await _pumpDashboard(tester, [_reading(1, DateTime.now().subtract(const Duration(minutes: 5)))]);

    expect(find.textContaining('Нет свежих данных. Обновлено 5 мин назад'), findsOneWidget);
    expect(_cardOpacities(tester).every((o) => o < 1.0), isTrue);

    await tester.pumpWidget(const SizedBox());
  });

  testWidgets('a fresh reading looks as before: no stale line, full brightness', (tester) async {
    await _pumpDashboard(tester, [_reading(1, DateTime.now().subtract(const Duration(seconds: 6)))]);

    expect(find.text('Только что'), findsOneWidget);
    expect(find.textContaining('Нет свежих данных'), findsNothing);
    expect(_cardOpacities(tester).every((o) => o == 1.0), isTrue);

    await tester.pumpWidget(const SizedBox());
  });
}
