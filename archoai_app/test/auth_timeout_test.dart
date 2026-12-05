// app-3: gotrue has no timeout of its own. Sign-in and sign-up on a server
// that never answers (the Pi's LAN address on mobile data) must end within
// 15 s with a TimeoutException, which also starts the failover to the other
// server (isConnectionError). The server is a MockClient that never answers:
// no network.
import 'dart:async';

import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  setUpAll(() async {
    SharedPreferences.setMockInitialValues({});
    await Supabase.initialize(
      url: 'http://pi.test:54321',
      publishableKey: 'sb_publishable_test',
      httpClient: MockClient((_) => Completer<http.Response>().future),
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
}
