// The SPIKE history that the dashboard, the detail chart and the AI insight
// get (SupabaseSpikeData.history): only the real rows (app-1, contract-5,
// static-3, failover-8) and the whole 24 hours even when the ESP32 posts every
// 6 s, while PostgREST returns at most 1000 rows per request (app-7,
// contract-4). A fake PostgREST (MockClient) stands in for the server; Gemini
// is a MockClient too. No network, no real keys.
import 'dart:convert';

import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/models/sensor_metric.dart';
import 'package:archoai_app/screens/dashboard/metric_detail_screen.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

/// Rows of public.sensor_data on the fake server.
List<Map<String, dynamic>> _table = [];

/// Every request the fake server answered.
final List<Uri> _requests = [];

/// PostgREST's max_rows (supabase/config.toml; the cloud has the same default).
const int _maxRows = 1000;

Map<String, dynamic> _row(int id, DateTime at, {double temperature = 21.0, double humidity = 45.0}) => {
      'id': id,
      'temperature': temperature,
      'humidity': humidity,
      'air_quality': 900.0,
      'air_ppm': 600.0,
      'soil_moisture': null,
      'soil_temperature': null,
      // The way PostgREST prints a timestamptz.
      'created_at': at.toUtc().toIso8601String().replaceFirst('Z', '+00:00'),
    };

DateTime _createdAt(Map<String, dynamic> row) => DateTime.parse(row['created_at'] as String);

/// Answers /rest/v1/sensor_data like PostgREST: created_at=gte/gt/lte/lt (each
/// may be repeated), order=created_at|id .asc|desc (several keys allowed),
/// offset, limit, and never more than [_maxRows] rows.
http.Response _answer(http.Request request) {
  _requests.add(request.url);
  if (request.url.path != '/rest/v1/sensor_data') {
    return http.Response('{"message":"not found"}', 404, request: request);
  }
  final q = request.url.queryParametersAll;
  var rows = List<Map<String, dynamic>>.of(_table);
  for (final filter in q['created_at'] ?? const <String>[]) {
    final dot = filter.indexOf('.');
    final op = filter.substring(0, dot);
    final bound = DateTime.parse(filter.substring(dot + 1));
    rows = rows.where((row) {
      final c = _createdAt(row).compareTo(bound);
      return switch (op) {
        'gte' => c >= 0,
        'gt' => c > 0,
        'lte' => c <= 0,
        'lt' => c < 0,
        _ => throw UnsupportedError('filter $filter'),
      };
    }).toList();
  }
  final order = q['order']?.first;
  if (order != null) {
    final keys = [
      for (final term in order.split(',')) (column: term.split('.')[0], desc: term.split('.')[1] == 'desc'),
    ];
    rows.sort((a, b) {
      for (final key in keys) {
        final c = switch (key.column) {
          'created_at' => _createdAt(a).compareTo(_createdAt(b)),
          'id' => (a['id'] as int).compareTo(b['id'] as int),
          _ => throw UnsupportedError('order $order'),
        };
        if (c != 0) return key.desc ? -c : c;
      }
      return 0;
    });
  }
  rows = rows.skip(int.tryParse(q['offset']?.first ?? '') ?? 0).toList();
  var limit = int.tryParse(q['limit']?.first ?? '') ?? _maxRows;
  if (limit > _maxRows) limit = _maxRows;
  if (rows.length > limit) rows = rows.sublist(0, limit);
  return http.Response(
    jsonEncode(rows),
    200,
    request: request,
    headers: {'content-type': 'application/json; charset=utf-8'},
  );
}

/// The Gemini request MetricDetailScreen sends for [history] (no network: the
/// Gemini SDK's HTTP client is a MockClient).
Future<String> _insightPrompt(WidgetTester tester, List<SensorData> history) async {
  final prompts = <String>[];
  await http.runWithClient(() async {
    await tester.pumpWidget(MaterialApp(
      home: MetricDetailScreen(metric: SensorMetric.airTemperature, history: history),
    ));
    for (var i = 0; i < 20 && prompts.isEmpty; i++) {
      await tester.pump(const Duration(milliseconds: 100));
    }
  }, () => MockClient((request) async {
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
            'index': 0,
          },
        ],
      }),
      200,
      request: request,
      headers: {'content-type': 'application/json'},
    );
  }));
  await tester.pumpWidget(const SizedBox());
  expect(prompts, hasLength(1), reason: 'one Gemini request');
  return prompts.single;
}

String? _temperatureLine(String prompt) =>
    RegExp(r'Air temperature \(°C\): Current: [0-9.]+, Avg: [0-9.]+, Peak: [0-9.]+').firstMatch(prompt)?.group(0);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await Supabase.initialize(
      url: 'http://pi.test:54321',
      publishableKey: 'sb_publishable_test',
      httpClient: MockClient((request) async => _answer(request)),
      authOptions: const FlutterAuthClientOptions(
        localStorage: EmptyLocalStorage(),
        detectSessionInUri: false,
        autoRefreshToken: false,
      ),
    );
  });

  tearDownAll(() => Supabase.instance.dispose());

  setUp(_requests.clear);

  group('only real readings', () {
    test('three readings come back as they are: no generated points', () async {
      final now = DateTime.now();
      _table = [
        for (var i = 0; i < 3; i++)
          _row(100 + i, now.subtract(Duration(minutes: 20 - 10 * i)), temperature: 31.5, humidity: 71),
      ];

      final rows = await const SupabaseSpikeData().history(hours: 24);

      expect(rows.map((r) => r.id), [100, 101, 102]);
      expect(rows.map((r) => r.temperature), everyElement(31.5));
      expect(rows.map((r) => r.soilMoisture), everyElement(isNull), reason: 'the device has no soil sensor');
    });

    test('a day without readings gives an empty history', () async {
      _table = [];
      expect(await const SupabaseSpikeData().history(hours: 24), isEmpty);
    });
  });

  group('the whole 24 hours', () {
    test('a day of readings every 6 s comes back whole, oldest first, without older rows', () async {
      final now = DateTime.now();
      const perDay = 24 * 60 * 10; // 14 400
      _table = [
        for (var i = 0; i < perDay; i++) _row(i + 1, now.subtract(Duration(seconds: 6 * (perDay - i) - 3))),
        // From the day before: outside the window.
        for (var i = 0; i < 50; i++) _row(100000 + i, now.subtract(Duration(hours: 25, minutes: i))),
      ];

      final rows = await const SupabaseSpikeData().history(hours: 24);

      expect(rows, hasLength(perDay));
      expect(rows.map((r) => r.id).toSet(), hasLength(perDay), reason: 'no row twice');
      for (var i = 1; i < rows.length; i++) {
        expect(rows[i].createdAt.isAfter(rows[i - 1].createdAt), isTrue, reason: 'oldest first, at $i');
      }
      final span = rows.last.createdAt.difference(rows.first.createdAt);
      expect(span, greaterThan(const Duration(hours: 23, minutes: 59)),
          reason: '${rows.length} rows cover ${span.inMinutes} min');
      for (final url in _requests) {
        expect(int.parse(url.queryParameters['limit']!), lessThanOrEqualTo(_maxRows));
      }
    });

    test('readings sharing one timestamp across a page boundary are all kept', () async {
      final now = DateTime.now();
      // 900 newer rows, then 300 with one timestamp: the first page of 1000
      // ends in the middle of those 300.
      final same = now.subtract(const Duration(hours: 1));
      _table = [
        for (var i = 0; i < 900; i++) _row(i + 1, now.subtract(Duration(seconds: 2 * (i + 1)))),
        for (var i = 0; i < 300; i++) _row(5000 + i, same),
      ];

      final rows = await const SupabaseSpikeData().history(hours: 24);

      expect(rows, hasLength(1200));
      expect(rows.map((r) => r.id).toSet(), hasLength(1200));
    });
  });

  // static-3: the detail screen's AI insight is built from the history the
  // dashboard loaded. Three readings of a hot, humid room (31 °C, 82 %).
  group('AI insight of the detail screen', () {
    const realSummary = 'Air temperature (°C): Current: 31.0, Avg: 31.0, Peak: 31.0';

    setUp(() {
      final now = DateTime.now();
      _table = [
        for (var i = 0; i < 3; i++)
          {
            ..._row(200 + i, now.subtract(Duration(minutes: 10 * (2 - i))), temperature: 31.0, humidity: 82.0),
            'air_ppm': 1500.0,
          },
      ];
      dotenv.testLoad(fileInput: 'GEMINI_API_KEY=test-gemini-key\nGROQ_API_KEY=\n');
    });

    tearDown(() => dotenv.testLoad(fileInput: ''));

    Future<List<SensorData>> dashboardHistory(WidgetTester tester) async =>
        (await tester.runAsync(() => const SupabaseSpikeData().history(hours: 24)))!;

    testWidgets('uses the real readings (history as the dashboard loaded it)', (tester) async {
      final history = await dashboardHistory(tester);
      final prompt = await _insightPrompt(tester, history);
      expect(_temperatureLine(prompt), realSummary, reason: 'history given to the screen: ${history.length} rows');
    });

    testWidgets('uses the real readings (after the realtime stream appended the newest row)', (tester) async {
      final history = [...await dashboardHistory(tester), SensorData.fromJson(_table.last)];
      final prompt = await _insightPrompt(tester, history);
      expect(_temperatureLine(prompt), realSummary, reason: 'history given to the screen: ${history.length} rows');
    });
  });
}
