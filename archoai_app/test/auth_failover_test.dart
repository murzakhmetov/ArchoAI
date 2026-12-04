// Sign-in on the other server when the active one gives no answer (the Pi's
// local address on mobile data). A fake HTTP client stands in for the cloud.
import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/services/auth_failover.dart';
import 'package:archoai_app/services/backend_config.dart';
import 'package:archoai_app/services/session_store.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const cloud = BackendEndpoint(
  choice: ServerChoice.fallback,
  url: 'https://abcdefghijklmnop.supabase.co',
  publishableKey: 'cloud-key',
);

Map<String, dynamic> sessionJson(String email) => {
      'access_token': 'access-$email',
      'token_type': 'bearer',
      'expires_in': 3600,
      'refresh_token': 'refresh-$email',
      'user': {
        'id': '00000000-0000-0000-0000-000000000001',
        'aud': 'authenticated',
        'email': email,
        'created_at': '2026-11-27T00:00:00Z',
        'app_metadata': <String, dynamic>{},
        'user_metadata': <String, dynamic>{},
      },
    };

http.Response json(int status, Object body) =>
    http.Response(jsonEncode(body), status, headers: {'content-type': 'application/json'});

Future<SessionStore> emptyStore() async {
  SharedPreferences.setMockInitialValues({});
  return SessionStore(await SharedPreferences.getInstance());
}

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  group('isConnectionError', () {
    test('no answer from the server', () {
      expect(isConnectionError(AuthRetryableFetchException(message: 'Software caused connection abort')), isTrue);
      expect(isConnectionError(http.ClientException('Connection refused')), isTrue);
      expect(isConnectionError(TimeoutException('slow')), isTrue);
    });

    test('a refused sign-in is not one', () {
      expect(isConnectionError(const AuthApiException('Invalid login credentials', statusCode: '400')), isFalse);
      expect(isConnectionError(Exception('other')), isFalse);
    });
  });

  group('AuthFailover.signIn', () {
    test('signs in on the target and keeps the session under its key', () async {
      final requests = <http.Request>[];
      final store = await emptyStore();
      final response = await AuthFailover.signIn(
        target: cloud,
        email: 'ana@example.org',
        password: 'secret-password',
        store: store,
        httpClient: MockClient((r) async {
          requests.add(r);
          return json(200, sessionJson('ana@example.org'));
        }),
      );

      expect(response.session, isNotNull);
      expect(requests.single.url.host, 'abcdefghijklmnop.supabase.co');
      expect(requests.single.url.path, '/auth/v1/token');
      expect(store.emailOf(cloud), 'ana@example.org');
    });

    test('register: signs up there', () async {
      final requests = <http.Request>[];
      final store = await emptyStore();
      await AuthFailover.signIn(
        target: cloud,
        email: 'ana@example.org',
        password: 'secret-password',
        register: true,
        store: store,
        httpClient: MockClient((r) async {
          requests.add(r);
          return json(200, sessionJson('ana@example.org'));
        }),
      );
      expect(requests.single.url.path, '/auth/v1/signup');
      expect(store.emailOf(cloud), 'ana@example.org');
    });

    test('a wrong password is thrown and nothing is kept', () async {
      final store = await emptyStore();
      await expectLater(
        AuthFailover.signIn(
          target: cloud,
          email: 'ana@example.org',
          password: 'wrong',
          store: store,
          httpClient: MockClient((_) async => json(400, {
                'code': 400,
                'error_code': 'invalid_credentials',
                'msg': 'Invalid login credentials',
              })),
        ),
        throwsA(isA<AuthException>()),
      );
      expect(store.emailOf(cloud), isNull);
    });
  });
}
