import 'dart:async';
import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

import 'backend_config.dart';
import 'session_store.dart';

/// The server gave no answer at all (no network route, refused, timed out):
/// e.g. the Raspberry Pi's local address while the phone is on mobile data.
/// A refused sign-in (wrong password) is not one.
bool isConnectionError(Object error) =>
    error is AuthRetryableFetchException ||
    error is http.ClientException ||
    error is TimeoutException ||
    error is ServerCheckException;

/// Sign-in (or registration) on a server the app is not connected to yet,
/// used when the active server cannot be reached. The session is kept under
/// [target]'s key, so connecting to [target] afterwards starts signed in.
/// Errors (wrong password, no network) are thrown to the sign-in screen.
class AuthFailover {
  AuthFailover._();

  static const Duration timeout = Duration(seconds: 15);

  static Future<AuthResponse> signIn({
    required BackendEndpoint target,
    required String email,
    required String password,
    bool register = false,
    SessionStore? store,
    @visibleForTesting http.Client? httpClient,
  }) async {
    final client = SupabaseClient(
      target.url,
      target.publishableKey,
      httpClient: httpClient,
      // The implicit flow needs no code-verifier storage (see AccountMirror).
      authOptions: const AuthClientOptions(autoRefreshToken: false, authFlowType: AuthFlowType.implicit),
    );
    try {
      final response = await (register
              ? client.auth.signUp(email: email, password: password)
              : client.auth.signInWithPassword(email: email, password: password))
          .timeout(timeout);
      final session = response.session;
      if (session != null) {
        await (store ?? await SessionStore.open()).save(target, jsonEncode(session.toJson()));
      }
      return response;
    } finally {
      try {
        await client.dispose();
      } catch (_) {}
    }
  }
}
