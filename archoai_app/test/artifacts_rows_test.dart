// app-12: one artifacts row with created_at NULL (the column has no NOT NULL)
// made fromJson throw, which failed the whole list and the realtime stream.
// Seeding: getArtifacts used to insert four invented demo artifacts into an
// empty table of the real server; now an empty table stays empty and the
// screen says so. A fake PostgREST (MockClient) stands in for the server.
import 'dart:convert';
import 'dart:io';

import 'package:archoai_app/models/artifact_model.dart';
import 'package:archoai_app/screens/artifacts/artifacts_screen.dart';
import 'package:archoai_app/services/artifacts_source.dart';
import 'package:archoai_app/services/backend_service.dart';
import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _json = {'content-type': 'application/json; charset=utf-8'};

Map<String, dynamic> _row(String id, {Object? createdAt = '2026-12-01T10:00:00+00:00', Object? name = 'Амфора'}) => {
      'id': id,
      'name': name,
      'image_path': '',
      'created_at': createdAt,
    };

class _Artifacts implements ArtifactsSource {
  _Artifacts(this.list);
  final List<ArtifactModel> list;

  @override
  Future<List<ArtifactModel>> load() async => list;

  @override
  Stream<List<ArtifactModel>> stream() => const Stream.empty();
}

/// A session that looks real enough for gotrue (the token is not verified).
String _sessionJson() {
  String b64(Map<String, Object?> m) => base64Url.encode(utf8.encode(jsonEncode(m))).replaceAll('=', '');
  final exp = DateTime.now().add(const Duration(hours: 1)).millisecondsSinceEpoch ~/ 1000;
  final token = '${b64({'alg': 'HS256', 'typ': 'JWT'})}.${b64({'sub': 'u1', 'exp': exp, 'role': 'authenticated'})}.sig';
  return jsonEncode({
    'access_token': token,
    'token_type': 'bearer',
    'expires_in': 3600,
    'expires_at': exp,
    'refresh_token': 'r',
    'user': {
      'id': 'u1',
      'aud': 'authenticated',
      'role': 'authenticated',
      'email': 'a@b.kz',
      'app_metadata': <String, Object?>{},
      'user_metadata': <String, Object?>{},
      'created_at': '2026-01-01T00:00:00Z',
    },
  });
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('ArtifactModel dates and rows', () {
    test('a row with created_at null parses and keeps its data', () {
      final artifact = ArtifactModel.fromJson(_row('a1', createdAt: null));
      expect(artifact.name, 'Амфора');
      expect(artifact.createdAt.millisecondsSinceEpoch, 0);
    });

    test('an unreadable date does not throw either', () {
      expect(ArtifactModel.fromJson(_row('a1', createdAt: 'not a date')).createdAt.millisecondsSinceEpoch, 0);
      expect(ArtifactModel.fromJson(_row('a1', createdAt: 12345)).createdAt.millisecondsSinceEpoch, 0);
    });

    test('a real date is still read as before', () {
      expect(ArtifactModel.fromJson(_row('a1')).createdAt.toUtc(), DateTime.utc(2026, 12, 1, 10));
    });

    test('parseRows keeps the good rows and drops only the ones that cannot be shown', () {
      final list = ArtifactModel.parseRows([
        _row('a1'),
        _row('a2', createdAt: null),
        _row('a3', name: null), // no name: cannot be shown
        'not a row',
        _row('a4'),
      ]);
      expect(list.map((a) => a.id), ['a1', 'a2', 'a4']);
    });
  });

  group('SupabaseService.getArtifacts', () {
    late Directory docs;
    late List<http.BaseRequest> requests;

    setUp(() async {
      docs = await Directory.systemTemp.createTemp('archoai_rows_test_');
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
        const MethodChannel('plugins.flutter.io/path_provider'),
        (call) async => call.method == 'getApplicationDocumentsDirectory' ? docs.path : null,
      );
      SharedPreferences.setMockInitialValues({});
      BackendService.mirrorAccounts = false;
      requests = [];
    });

    tearDown(() async {
      BackendService.mirrorAccounts = true;
      TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
          .setMockMethodCallHandler(const MethodChannel('plugins.flutter.io/path_provider'), null);
      await Supabase.instance.dispose();
      await docs.delete(recursive: true);
    });

    /// Signed in on a fake server whose artifacts table holds [table].
    Future<T> signedIn<T>(List<Object?> table, Future<T> Function() body) {
      final client = MockClient((request) async {
        requests.add(request);
        final path = request.url.path;
        if (path == '/auth/v1/token') return http.Response(_sessionJson(), 200, headers: _json, request: request);
        if (path == '/rest/v1/sensor_data') return http.Response('[]', 200, headers: _json, request: request);
        if (path == '/rest/v1/artifacts' && request.method == 'GET') {
          return http.Response(jsonEncode(table), 200, headers: _json, request: request);
        }
        return http.Response('{"message":"not found"}', 404, headers: _json, request: request);
      });
      return http.runWithClient(() async {
        final error = await BackendService.instance
            .initialize({'SUPABASE_URL': 'http://192.168.1.61:54321', 'SUPABASE_KEY': 'pi-key'});
        expect(error, isNull);
        await SupabaseService.instance.signIn('a@b.kz', 'secret-password');
        expect(SupabaseService.instance.isLoggedIn, isTrue);
        return body();
      }, () => client);
    }

    test('one row with created_at null does not fail the list', () async {
      final list = await signedIn(
        [_row('a1'), _row('a2', createdAt: null), _row('a3', name: null)],
        () => SupabaseService.instance.getArtifacts(),
      );
      expect(list.map((a) => a.id), ['a1', 'a2']);
    });

    test('an empty table stays empty: nothing is written to the server', () async {
      final list = await signedIn(const [], () => SupabaseService.instance.getArtifacts());
      expect(list, isEmpty);
      final writes = requests.where((r) => r.url.path == '/rest/v1/artifacts' && r.method != 'GET');
      expect(writes, isEmpty, reason: 'invented artifacts must never be inserted');
    });
  });

  testWidgets('an empty server shows an honest Russian empty state', (tester) async {
    tester.view.physicalSize = const Size(800, 2400);
    tester.view.devicePixelRatio = 1.0;
    addTearDown(tester.view.reset);
    await tester.pumpWidget(MaterialApp(home: ArtifactsScreen(artifactsSource: _Artifacts(const []))));
    await tester.pump();
    await tester.pump();
    expect(find.textContaining('На этом сервере пока нет артефактов'), findsOneWidget);
  });
}
