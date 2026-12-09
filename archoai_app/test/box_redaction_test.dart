// app-4: the Firebase DB token (FIREBASE_DB_AUTH) travels in the request URL
// (?auth=...). A failed request must not put it in the error BoxService
// throws, and no error text of the dashboard shows a credential either. Since
// 1.1.5 the BOX tab has no fan card, so it shows no Firebase error at all.
import 'dart:async';

import 'package:archoai_app/models/box_data.dart';
import 'package:archoai_app/models/sensor_data.dart';
import 'package:archoai_app/screens/dashboard/box_tab.dart';
import 'package:archoai_app/screens/dashboard/dashboard_screen.dart';
import 'package:archoai_app/services/box_readings_service.dart';
import 'package:archoai_app/services/box_service.dart';
import 'package:archoai_app/services/spike_data_source.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:archoai_app/models/demo_readings.dart';

const _token = 'TESTTOKEN-123';

class _Readings implements BoxReadingsSource {
  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async =>
      [BoxReading(temperature: 22.0, humidity: 50.0, createdAt: DateTime.now())];
}

/// A readings request that fails with credentials in its URL.
class _FailingReadings implements BoxReadingsSource {
  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async => throw http.ClientException(
        'Connection failed',
        Uri.parse('https://x.example/rest/v1/box_data?auth=$_token&apikey=sb_secret_0123456789abcdef'),
      );
}

/// Every visible text of the screen, joined.
String _screenText(WidgetTester tester) => [
      for (final text in tester.widgetList<Text>(find.byType(Text))) text.data ?? text.textSpan?.toPlainText() ?? '',
    ].join(' | ');

void _tallScreen(WidgetTester tester) {
  tester.view.physicalSize = const Size(800, 3000);
  tester.view.devicePixelRatio = 1.0;
  addTearDown(tester.view.reset);
}

void main() {
  // These tests check the tabs with real readings, or none: no example values.
  DemoReadings.enabled = false;
  group('BoxService errors', () {
    test('a failed request is a BoxServiceException without the token', () async {
      final service = BoxService(
        databaseUrl: 'https://db.example',
        authToken: _token,
        client: MockClient((request) async => throw http.ClientException('Connection failed', request.url)),
      );
      Object? error;
      try {
        await service.fetch();
      } catch (e) {
        error = e;
      }
      expect(error, isA<BoxServiceException>());
      expect('$error', isNot(contains(_token)));
      expect('$error', contains('Connection failed'), reason: 'the cause is still told');
    });

    testWidgets('a request that hangs ends with a readable BoxServiceException', (tester) async {
      final service = BoxService(
        authToken: _token,
        client: MockClient((_) => Completer<http.Response>().future),
      );
      Object? error;
      unawaited(service.fetch().then<void>((_) {}, onError: (Object e) {
        error = e;
      }));
      await tester.pump(const Duration(seconds: 9));

      expect(error, isA<BoxServiceException>());
      expect('$error', contains('8 с'));
      expect('$error', isNot(contains(_token)));
    });
  });

  group('BoxTab', () {
    testWidgets('the data-server error banner shows no credential and nothing about Firebase', (tester) async {
      _tallScreen(tester);
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: BoxTab(readings: _FailingReadings()))));
      await tester.pump();
      await tester.pump();

      expect(find.textContaining('Нет связи с сервером данных'), findsOneWidget);
      final text = _screenText(tester);
      expect(text, contains('Connection failed'));
      expect(text, isNot(contains(_token)));
      expect(text, isNot(contains('sb_secret_0123456789abcdef')));
      expect(text, isNot(contains('Firebase')));

      await tester.pumpWidget(const SizedBox());
    });
  });

  testWidgets('the SPIKE load error panel does not show a credential', (tester) async {
    _tallScreen(tester);
    await tester.pumpWidget(MaterialApp(
      home: DashboardScreen(
        spikeData: _FailingSpike(),
        boxReadings: _Readings(),
      ),
    ));
    await tester.pump();

    expect(find.text('Ошибка загрузки данных'), findsOneWidget);
    final text = _screenText(tester);
    expect(text, contains('Connection failed'));
    expect(text, isNot(contains('sb_secret_0123456789abcdef')));
    expect(text, isNot(contains('SIGNED-URL-TOKEN')));

    await tester.pumpWidget(const SizedBox());
  });
}

class _FailingSpike implements SpikeDataSource {
  @override
  Future<SensorData?> latest() async => throw http.ClientException(
        'Connection failed',
        Uri.parse('https://x.example/rest/v1/sensor_data?token=SIGNED-URL-TOKEN&apikey=sb_secret_0123456789abcdef'),
      );

  @override
  Future<List<SensorData>> history({int hours = 24}) async => const [];

  @override
  Stream<List<Map<String, dynamic>>> stream() => const Stream.empty();
}
