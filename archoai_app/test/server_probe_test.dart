// app-11: the server probe accepted any HTTP 200, so a captive-portal page at
// the Pi's plain-HTTP address counted as a working Supabase, Auto picked it
// and the sign-in form sent the password to the portal. Only a genuine
// PostgREST answer (JSON array, JSON content type, no redirect) may count,
// and the password is sent only to a server that passed the probe just now.
// Every server is a MockClient: no network.
import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/services/auth_failover.dart';
import 'package:archoai_app/services/backend_config.dart';
import 'package:archoai_app/services/backend_service.dart';
import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _pi = 'http://192.168.1.61:54321';
const _json = {'content-type': 'application/json; charset=utf-8'};
const _html = {'content-type': 'text/html; charset=utf-8'};

final _endpoint = BackendConfig.fromEnv({'SUPABASE_URL': _pi, 'SUPABASE_KEY': 'pi-key'}).primary;

Future<bool> _probe(http.Response Function(http.BaseRequest request) answer) {
  return http.runWithClient(
    () => BackendService.instance.isReachable(_endpoint),
    () => MockClient((request) async => answer(request)),
  );
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('isGenuineSupabaseAnswer', () {
    bool check(int status, Map<String, String> headers, String body) =>
        isGenuineSupabaseAnswer(status: status, headers: headers, body: body);

    test('an empty or filled JSON array is genuine', () {
      expect(check(200, _json, '[]'), isTrue);
      expect(check(200, _json, '[{"id":7}]'), isTrue);
      expect(check(200, {'content-type': 'application/json'}, '[]'), isTrue);
    });

    test('anything else is not', () {
      expect(check(200, _html, '<html><body>Welcome to the Wi-Fi</body></html>'), isFalse);
      expect(check(200, {'content-type': 'text/plain'}, '[]'), isFalse);
      expect(check(200, const {}, '[]'), isFalse);
      expect(check(200, _json, '{"message":"hi"}'), isFalse);
      expect(check(200, _json, '[1,2]'), isFalse);
      expect(check(200, _json, 'not json'), isFalse);
      expect(check(200, _json, ''), isFalse);
      expect(check(401, _json, '[]'), isFalse);
      expect(check(302, _json, '[]'), isFalse);
    });
  });

  test('a failed probe counts as no answer, so the sign-in failover can run', () {
      expect(isConnectionError(const ServerCheckException('192.168.1.61')), isTrue);
  });

  group('BackendService.isReachable', () {
    test('a captive-portal page with status 200 is not a server', () async {
      expect(await _probe((r) => http.Response('<html><body>Log in</body></html>', 200, headers: _html, request: r)),
          isFalse);
    });

    test('a JSON array from PostgREST is a server', () async {
      expect(await _probe((r) => http.Response('[]', 200, headers: _json, request: r)), isTrue);
      expect(await _probe((r) => http.Response('[{"id":3}]', 200, headers: _json, request: r)), isTrue);
    });

    test('redirects are not followed and a redirect is not an answer', () async {
      http.BaseRequest? seen;
      final ok = await _probe((r) {
        seen = r;
        return http.Response('', 302, headers: {'location': 'http://portal.example/login'}, request: r);
      });
      expect(ok, isFalse);
      expect(seen!.followRedirects, isFalse);
    });

    test('a wrong key, a server error and plain text are not an answer', () async {
      expect(await _probe((r) => http.Response('{"message":"Invalid API key"}', 401, headers: _json, request: r)),
          isFalse);
      expect(await _probe((r) => http.Response('[]', 503, headers: _json, request: r)), isFalse);
      expect(await _probe((r) => http.Response('[]', 200, request: r)), isFalse);
    });

    test('an endless body is cut off', () async {
      final ok = await http.runWithClient(
        () => BackendService.instance.isReachable(_endpoint),
        () => MockClient.streaming((request, _) async => http.StreamedResponse(
              Stream.periodic(const Duration(milliseconds: 1), (_) => List<int>.filled(16 * 1024, 0x20)),
              200,
              headers: _json,
              request: request,
            )),
      );
      expect(ok, isFalse);
    });
  });

  group('sign-in', () {
    Future<List<Uri>> signInAgainst(http.Response Function(http.BaseRequest request) rest) async {
      SharedPreferences.setMockInitialValues({});
      final seen = <Uri>[];
      final client = MockClient((request) async {
        seen.add(request.url);
        if (request.url.path.startsWith('/rest/v1/')) return rest(request);
        // The sign-in itself: a refused password is enough to see it was sent.
        return http.Response(jsonEncode({'code': 'invalid_credentials', 'message': 'Invalid login credentials'}), 400,
            headers: _json, request: request);
      });
      await http.runWithClient(() async {
        final error = await BackendService.instance.initialize({'SUPABASE_URL': _pi, 'SUPABASE_KEY': 'pi-key'});
        expect(error, isNull);
        await expectLater(SupabaseService.instance.signIn('a@b.kz', 'secret-password'), throwsA(anything));
      }, () => client);
      return seen;
    }

    tearDown(() => Supabase.instance.dispose());

    test('the password is not sent to a server that answers with a web page', () async {
      final seen = await signInAgainst(
          (r) => http.Response('<html>Portal</html>', 200, headers: _html, request: r));
      expect(seen.where((u) => u.path.startsWith('/auth/')), isEmpty);
    });

    test('the password is sent to a server that passes the probe', () async {
      final seen = await signInAgainst((r) => http.Response('[]', 200, headers: _json, request: r));
      expect(seen.where((u) => u.path.startsWith('/auth/v1/token')), isNotEmpty);
    });
  });
}
