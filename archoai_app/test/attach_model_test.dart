// attachModelToArtifact: a row still waiting for its model (the scanner's
// 'processing', or 'pending') gets the model and 'complete' in ONE write, so a
// dropped connection or a killed app can never leave a model on a row whose
// status says it has none. Other statuses keep their status. A fake PostgREST
// (MockClient) stands in for the server and applies the filters of each PATCH.
import 'dart:convert';
import 'dart:io';

import 'package:archoai_app/services/backend_service.dart';
import 'package:archoai_app/services/model_storage.dart';
import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter/services.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _json = {'content-type': 'application/json; charset=utf-8'};
const _link = 'http://192.168.1.61:54321/storage/v1/object/public/models-01/artifact_model_1_ab.glb';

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

/// Whether [row] matches one PostgREST filter value such as `eq.a1` or
/// `in.(processing,pending)` (values may be quoted).
bool _matches(Object? value, String filter) {
  if (filter.startsWith('eq.')) return '$value' == filter.substring(3);
  if (filter.startsWith('in.(') && filter.endsWith(')')) {
    final options = filter
        .substring(4, filter.length - 1)
        .split(',')
        .map((o) => o.trim().replaceAll('"', ''));
    return options.contains('$value');
  }
  throw StateError('filter not understood by the fake: $filter');
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  late Directory docs;
  late Map<String, Map<String, Object?>> table;
  late List<Map<String, Object?>> patches; // the body of every PATCH, in order

  setUp(() async {
    docs = await Directory.systemTemp.createTemp('archoai_attach_test_');
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger.setMockMethodCallHandler(
      const MethodChannel('plugins.flutter.io/path_provider'),
      (call) async => call.method == 'getApplicationDocumentsDirectory' ? docs.path : null,
    );
    SharedPreferences.setMockInitialValues({});
    BackendService.mirrorAccounts = false;
    table = {};
    patches = [];
  });

  tearDown(() async {
    BackendService.mirrorAccounts = true;
    TestDefaultBinaryMessengerBinding.instance.defaultBinaryMessenger
        .setMockMethodCallHandler(const MethodChannel('plugins.flutter.io/path_provider'), null);
    await Supabase.instance.dispose();
    await docs.delete(recursive: true);
  });

  Future<void> attach(String id, {bool failSecondWrite = false}) {
    final client = MockClient((request) async {
      final path = request.url.path;
      if (path == '/auth/v1/token') return http.Response(_sessionJson(), 200, headers: _json, request: request);
      // the check that this is a real Supabase server before the password goes there
      if (path == '/rest/v1/sensor_data') return http.Response('[]', 200, headers: _json, request: request);
      if (path == '/rest/v1/artifacts' && request.method == 'PATCH') {
        final body = (jsonDecode(request.body) as Map).cast<String, Object?>();
        patches.add(body);
        if (failSecondWrite && patches.length == 2) throw http.ClientException('connection reset');
        final filters = Map.of(request.url.queryParameters)..remove('select');
        final changed = <Map<String, Object?>>[];
        for (final row in table.values) {
          if (filters.entries.every((f) => _matches(row[f.key], f.value))) {
            row.addAll(body);
            changed.add({'id': row['id']});
          }
        }
        return http.Response(jsonEncode(changed), 200, headers: _json, request: request);
      }
      return http.Response('{"message":"not found"}', 404, headers: _json, request: request);
    });
    return http.runWithClient(() async {
      final error = await BackendService.instance
          .initialize({'SUPABASE_URL': 'http://192.168.1.61:54321', 'SUPABASE_KEY': 'pi-key'});
      expect(error, isNull);
      await SupabaseService.instance.signIn('a@b.kz', 'secret-password');
      await SupabaseService.instance.attachModelToArtifact(
        id,
        const StoredModel(
            bucketId: 'models-01', objectPath: 'artifact_model_1_ab.glb', url: _link, sizeBytes: 64, fileId: 'f1'),
      );
    }, () => client);
  }

  Map<String, Object?> row(String status, {String? task = 'task-1', String? model}) =>
      {'id': 'a1', 'status': status, 'model_url': model, 'model_file_id': null, 'tripo_task_id': task};

  for (final status in modelWaitingStatuses) {
    test("a '$status' row gets the model and 'complete' in one write", () async {
      table['a1'] = row(status);
      await attach('a1');
      expect(patches, hasLength(1), reason: 'model and status must change together');
      expect(patches.single, {'model_url': _link, 'model_file_id': 'f1', 'tripo_task_id': null, 'status': 'complete'});
      expect(table['a1'], {
        'id': 'a1',
        'status': 'complete',
        'model_url': _link,
        'model_file_id': 'f1',
        'tripo_task_id': null,
      });
    });
  }

  for (final status in ['complete', 'cataloged']) {
    test("a '$status' row keeps its status and gets the model", () async {
      table['a1'] = row(status, task: null, model: status == 'complete' ? 'http://old/model.glb' : null);
      await attach('a1');
      expect(patches.last.containsKey('status'), isFalse);
      expect(table['a1']!['status'], status);
      expect(table['a1']!['model_url'], _link);
    });
  }

  test('a row that is gone (or not ours) throws', () async {
    await expectLater(attach('a1'), throwsA(isA<StateError>()));
  });

  test('a waiting row never ends with a model but without complete, even if a second write fails', () async {
    table['a1'] = row('processing');
    await attach('a1', failSecondWrite: true); // there is no second write for such a row
    expect(table['a1']!['status'], 'complete');
    expect(table['a1']!['model_url'], _link);
  });
}
