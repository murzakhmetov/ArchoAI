import 'dart:async';

import 'package:archoai_app/models/artifact_location.dart';
import 'package:archoai_app/services/phone_location.dart';
import 'package:archoai_app/widgets/artifact_location_row.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';

class _FakeLocator implements PhoneLocationSource {
  _FakeLocator(this.answer);
  final Future<PhoneFix> Function() answer;
  int calls = 0;

  @override
  Future<PhoneFix> current() {
    calls++;
    return answer();
  }
}

const _loc = ArtifactLocation(
  artifactId: 'a1',
  latitude: 43.2389,
  longitude: 76.8897,
  accuracy: 12.4,
);

Widget _host(Widget child) => MaterialApp(home: Scaffold(body: Center(child: child)));

void main() {
  group('ArtifactLocation', () {
    test('parses a row of artifact_locations', () {
      final loc = ArtifactLocation.fromJson({
        'artifact_id': 'a1',
        'latitude': 43.2389,
        'longitude': '76.8897',
        'accuracy': 12.4,
        'updated_at': '2026-12-03T09:00:00+00:00',
      });
      expect(loc, isNotNull);
      expect(loc!.latitude, 43.2389);
      expect(loc.longitude, 76.8897);
      expect(loc.accuracy, 12.4);
      expect(loc.updatedAt, DateTime.utc(2026, 12, 3, 9));
    });

    test('rejects rows without a usable position', () {
      expect(ArtifactLocation.fromJson({'artifact_id': 'a1', 'latitude': 91, 'longitude': 0}), isNull);
      expect(ArtifactLocation.fromJson({'artifact_id': 'a1', 'latitude': 0, 'longitude': 181}), isNull);
      expect(ArtifactLocation.fromJson({'latitude': 1, 'longitude': 1}), isNull);
      expect(ArtifactLocation.fromJson({'artifact_id': 'a1', 'latitude': null, 'longitude': 1}), isNull);
      expect(ArtifactLocation.fromJson({'artifact_id': 'a1', 'latitude': 1, 'longitude': 1, 'accuracy': -3})!.accuracy, isNull);
    });

    test('an accuracy the database would refuse is dropped (contract-13)', () {
      ArtifactLocation at(double? accuracy) =>
          ArtifactLocation(artifactId: 'a1', latitude: 1, longitude: 2, accuracy: accuracy);
      expect(at(12.5).toUpsertJson()['accuracy'], 12.5);
      expect(at(0).toUpsertJson()['accuracy'], 0);
      expect(at(100000).toUpsertJson()['accuracy'], 100000);
      expect(at(-1).toUpsertJson()['accuracy'], isNull);
      expect(at(double.nan).toUpsertJson()['accuracy'], isNull);
      expect(at(double.infinity).toUpsertJson()['accuracy'], isNull);
      expect(at(150000).toUpsertJson()['accuracy'], isNull);
      expect(at(null).toUpsertJson()['accuracy'], isNull);

      Map<String, dynamic> row(Object? accuracy, [Object? lat = 1]) =>
          {'artifact_id': 'a1', 'latitude': lat, 'longitude': 2, 'accuracy': accuracy};
      expect(ArtifactLocation.fromJson(row(150000))!.accuracy, isNull);
      expect(ArtifactLocation.fromJson(row('NaN'))!.accuracy, isNull);
      expect(ArtifactLocation.fromJson(row(12.5))!.accuracy, 12.5);
      expect(ArtifactLocation.fromJson(row(5, 'NaN')), isNull, reason: 'NaN is not a position');
    });

    test('shows coordinates and opens the map at them', () {
      expect(_loc.coordinatesText, '43.23890, 76.88970');
      expect(_loc.mapsUri.host, 'www.google.com');
      expect(_loc.mapsUri.queryParameters['query'], '43.238900,76.889700');
      expect(_loc.toUpsertJson(), {'artifact_id': 'a1', 'latitude': 43.2389, 'longitude': 76.8897, 'accuracy': 12.4});
    });
  });

  group('tryLocate', () {
    test('returns the fix', () async {
      final fix = await tryLocate(_FakeLocator(() async => const PhoneFix(latitude: 1, longitude: 2, accuracy: 3)));
      expect(fix!.latitude, 1);
      expect(fix.longitude, 2);
    });

    test('returns null when the phone cannot tell', () async {
      expect(await tryLocate(_FakeLocator(() async => throw LocationUnavailable('denied'))), isNull);
      expect(await tryLocate(_FakeLocator(() async => throw StateError('plugin missing'))), isNull);
    });

    test('returns null when GPS hangs', () async {
      final hang = _FakeLocator(() => Completer<PhoneFix>().future);
      expect(await tryLocate(hang, timeout: const Duration(milliseconds: 20)), isNull);
    });
  });

  group('ArtifactLocationRow', () {
    testWidgets('without a location: "not set" and a button that takes the phone position', (tester) async {
      var taps = 0;
      await tester.pumpWidget(_host(ArtifactLocationRow(
        location: null,
        onOpenMap: (_) => fail('no map without a location'),
        onSetFromPhone: () => taps++,
      )));

      expect(find.text('не указано'), findsOneWidget);
      expect(find.text('Определить по телефону'), findsOneWidget);
      expect(find.textContaining('НИШ'), findsNothing);
      await tester.tap(find.byKey(const Key('artifact-location-set')));
      expect(taps, 1);
    });

    testWidgets('with a location: coordinates with accuracy open the map; the icon updates it', (tester) async {
      ArtifactLocation? opened;
      var taps = 0;
      await tester.pumpWidget(_host(ArtifactLocationRow(
        location: _loc,
        onOpenMap: (loc) => opened = loc,
        onSetFromPhone: () => taps++,
      )));

      expect(find.text('43.23890, 76.88970 (±12 м)'), findsOneWidget);
      await tester.tap(find.byKey(const Key('artifact-location-map')));
      expect(opened, same(_loc));
      await tester.tap(find.byKey(const Key('artifact-location-set')));
      expect(taps, 1);
    });

    for (final width in [288.0, 321.0]) {
      testWidgets('fits a ${width.round()} px card row (360/393 dp phones)', (tester) async {
        for (final loc in [null, _loc]) {
          await tester.pumpWidget(_host(SizedBox(
            width: width,
            child: ArtifactLocationRow(location: loc, onOpenMap: (_) {}, onSetFromPhone: () {}),
          )));
          expect(tester.takeException(), isNull, reason: 'location ${loc == null ? 'not set' : 'set'}');
          expect(find.byKey(const Key('artifact-location-set')), findsOneWidget);
        }
      });
    }

    testWidgets('while busy: a spinner instead of the button', (tester) async {
      await tester.pumpWidget(_host(ArtifactLocationRow(
        location: null,
        busy: true,
        onOpenMap: (_) {},
        onSetFromPhone: () {},
      )));

      expect(find.byType(CircularProgressIndicator), findsOneWidget);
      expect(find.byKey(const Key('artifact-location-set')), findsNothing);
    });
  });
  group('mergeLocations', () {
    ArtifactLocation at(String id, double lat, DateTime? t) =>
        ArtifactLocation(artifactId: id, latitude: lat, longitude: 0, updatedAt: t);
    final t1 = DateTime.utc(2026, 12, 3, 9);
    final t2 = DateTime.utc(2026, 12, 3, 10);

    test('a read that started before a save does not bring the old position back', () {
      final merged = mergeLocations({'a': at('a', 2, t2)}, {'a': at('a', 1, t1)});
      expect(merged['a']!.latitude, 2);
    });

    test('a newer row from the server wins, rows only on screen stay', () {
      final merged = mergeLocations(
        {'a': at('a', 1, t1), 'b': at('b', 5, t1)},
        {'a': at('a', 3, t2), 'c': at('c', 7, null)},
      );
      expect(merged['a']!.latitude, 3);
      expect(merged['b']!.latitude, 5);
      expect(merged['c']!.latitude, 7);
    });
  });
}
