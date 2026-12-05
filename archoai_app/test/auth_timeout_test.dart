// app-3: gotrue has no timeout of its own. Sign-in and sign-up on a server
// that never answers (the Pi's LAN address on mobile data) must end within
// 15 s with a TimeoutException, which also starts the failover to the other
// server (isConnectionError). The server is a MockClient that never answers:
// no network.
import 'dart:async';
import 'dart:convert';

import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

// What the fake server does with a request; by default it never answers.
Future<http.Response> Function(http.Request) handler = (_) => Completer<http.Response>().future;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await Supabase.initialize(
      url: 'http://pi.test:54321',
      publishableKey: 'sb_publishable_test',
      httpClient: MockClient((request) => handler(request)),
      authOptions: const FlutterAuthClientOptions(
        localStorage: EmptyLocalStorage(),
        detectSessionInUri: false,
        autoRefreshToken: false,
      ),
    );
  });

  tearDownAll(() => Supabase.instance.dispose());

  /// Runs [call] in fake time; returns its error after [wait], or null while it
  /// is still running.
  Future<Object?> errorAfter(WidgetTester tester, Future<Object?> Function() call, Duration wait) async {
    Object? error;
    unawaited(call().then<void>((_) {}, onError: (Object e) {
      error = e;
    }));
    await tester.pump(wait);
    return error;
  }

  testWidgets('sign-in on a server that never answers ends after 15 s', (tester) async {
    final error = await errorAfter(
      tester,
      () => SupabaseService.instance.signIn('reader@example.com', 'not-a-real-password'),
      const Duration(seconds: 16),
    );
    expect(error, isA<TimeoutException>());
  });

  testWidgets('sign-up on a server that never answers ends after 15 s', (tester) async {
    final error = await errorAfter(
      tester,
      () => SupabaseService.instance.signUp('reader@example.com', 'not-a-real-password'),
      const Duration(seconds: 16),
    );
    expect(error, isA<TimeoutException>());
  });

  // app-14: signing out with the server unreachable must finish quietly. The
  // local session is gone either way; only the token revocation is skipped.
  Future<void> signInLocally() async {
    final expires = DateTime.now().add(const Duration(hours: 1)).millisecondsSinceEpoch ~/ 1000;
    await Supabase.instance.client.auth.recoverSession(jsonEncode({
      'access_token': 'a.b.c',
      'token_type': 'bearer',
      'expires_in': 3600,
      'expires_at': expires,
      'refresh_token': 'refresh-test',
      'user': {
        'id': '00000000-0000-4000-8000-000000000001',
        'aud': 'authenticated',
        'app_metadata': <String, dynamic>{},
        'user_metadata': <String, dynamic>{},
        'created_at': '2026-01-01T00:00:00Z',
      },
    }));
    expect(Supabase.instance.client.auth.currentSession, isNotNull);
  }

  testWidgets('sign-out with the server unreachable completes and clears the session', (tester) async {
    await tester.runAsync(signInLocally);
    handler = (request) async => throw http.ClientException('Connection refused', request.url);
    Object? error;
    var done = false;
    await tester.runAsync(() async {
      try {
        await SupabaseService.instance.signOut();
      } catch (e) {
        error = e;
      }
      done = true;
    });
    expect(done, isTrue);
    expect(error, isNull);
    expect(Supabase.instance.client.auth.currentSession, isNull);
  });

  testWidgets('sign-out on a server that never answers ends after 10 s', (tester) async {
    await tester.runAsync(signInLocally);
    handler = (_) => Completer<http.Response>().future;
    Object? error;
    var done = false;
    unawaited(SupabaseService.instance.signOut().then<void>((_) => done = true, onError: (Object e) {
      error = e;
      done = true;
    }));
    await tester.pump(const Duration(seconds: 9));
    expect(done, isFalse);
    await tester.pump(const Duration(seconds: 2));
    expect(done, isTrue);
    expect(error, isNull);
    expect(Supabase.instance.client.auth.currentSession, isNull);
  });
}
