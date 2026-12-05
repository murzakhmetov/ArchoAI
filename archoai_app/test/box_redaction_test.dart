// app-4: the Firebase DB token (FIREBASE_DB_AUTH) travels in the request URL
// (?auth=...). A failed request must not put it on screen: not in the BOX
// error banner, not in the snack bar of a failed fan command, and no other
// error text of the dashboard shows a credential either.
import 'dart:async';
import 'dart:convert';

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

const _token = 'TESTTOKEN-123';

class _Readings implements BoxReadingsSource {
  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) async =>
      [BoxReading(temperature: 22.0, humidity: 50.0, createdAt: DateTime.now())];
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
    testWidgets('the Firebase error banner does not show the token', (tester) async {
      _tallScreen(tester);
      final service = BoxService(
        databaseUrl: 'https://db.example',
        authToken: _token,
        client: MockClient((request) async => throw http.ClientException('Connection failed', request.url)),
      );
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: BoxTab(service: service, readings: _Readings()))));
      await tester.pump();
      await tester.pump();

      expect(find.textContaining('Нет связи с Firebase'), findsOneWidget);
      expect(_screenText(tester), isNot(contains(_token)));

      await tester.pumpWidget(const SizedBox());
    });

    testWidgets('the snack bar of a failed fan command does not show the token', (tester) async {
      _tallScreen(tester);
      final fanState = {'fan_on': true, 'fan_power': 60, 'mode': 'auto', 'updated_at': DateTime.now().millisecondsSinceEpoch};
      final service = BoxService(
        databaseUrl: 'https://db.example',
        authToken: _token,
        client: MockClient((request) async {
          if (request.method == 'PATCH') throw http.ClientException('Connection reset by peer', request.url);
          return http.Response(jsonEncode({'state': fanState, 'control': {'mode': 'auto'}}), 200);
        }),
      );
      await tester.pumpWidget(MaterialApp(home: Scaffold(body: BoxTab(service: service, readings: _Readings()))));
      await tester.pump();
      await tester.pump();

      await tester.ensureVisible(find.byKey(const Key('fan-auto')));
      await tester.tap(find.byKey(const Key('fan-auto')));
      await tester.pump();
      await tester.pump();

      expect(find.textContaining('Не удалось отправить команду'), findsOneWidget);
      expect(_screenText(tester), isNot(contains(_token)));

      await tester.pumpWidget(const SizedBox());
      await tester.pump(const Duration(seconds: 10)); // the snack bar's own timer
    });
  });

  testWidgets('the SPIKE load error panel does not show a credential', (tester) async {
    _tallScreen(tester);
    await tester.pumpWidget(MaterialApp(
      home: DashboardScreen(
        spikeData: _FailingSpike(),
        boxService: BoxService(client: MockClient((_) async => http.Response('null', 200))),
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
