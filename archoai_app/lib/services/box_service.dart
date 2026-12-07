import 'dart:async';
import 'dart:convert';

import 'package:http/http.dart' as http;

import '../config/localization.dart';
import '../models/box_data.dart';
import 'redact.dart';

/// Database of the Box unit unless FIREBASE_DB_URL in .env names another one.
const String defaultFirebaseDbUrl =
    'https://wro-final-default-rtdb.asia-southeast1.firebasedatabase.app';

/// Reads the fan state and writes fan commands of the Box unit through the
/// Firebase Realtime Database REST API, so the app needs no native Firebase
/// setup (google-services.json). The Box readings are in Supabase
/// (BoxReadingsSource).
class BoxService {
  BoxService({
    String? databaseUrl,
    this.authToken,
    http.Client? client,
    this.timeout = const Duration(seconds: 8),
  })  : baseUrl = _normalize(databaseUrl),
        _client = client ?? http.Client();

  /// Builds the service from .env: FIREBASE_DB_URL and, when the database rules
  /// require it, FIREBASE_DB_AUTH (an ID token or a database secret).
  factory BoxService.fromEnv(Map<String, String> env, {http.Client? client}) {
    final token = env['FIREBASE_DB_AUTH']?.trim();
    return BoxService(
      databaseUrl: env['FIREBASE_DB_URL'],
      authToken: token == null || token.isEmpty ? null : token,
      client: client,
    );
  }

  final String baseUrl;
  final String? authToken;
  final Duration timeout;
  final http.Client _client;

  static String _normalize(String? url) {
    final value = (url ?? '').trim();
    final chosen = value.isEmpty ? defaultFirebaseDbUrl : value;
    return chosen.endsWith('/') ? chosen.substring(0, chosen.length - 1) : chosen;
  }

  Uri _uri(String path) => Uri.parse('$baseUrl/$path.json').replace(
        queryParameters: authToken == null ? null : {'auth': authToken!},
      );

  /// Fan state and control in one request.
  Future<FanSnapshot> fetch() async {
    final response = await _send(_client.get(_uri('box')), 'read');
    _check(response, 'read');
    return FanSnapshot.fromJson(jsonDecode(response.body));
  }

  /// Writes the fan command; the ESP32 picks it up on its next poll.
  Future<void> setControl(FanControl control) async {
    final response = await _send(
      _client.patch(
        _uri('box/control'),
        headers: const {'Content-Type': 'application/json'},
        body: jsonEncode(control.toJson()),
      ),
      'write',
    );
    _check(response, 'write');
  }

  /// Waits for [request] at most [timeout]. A failed or hanging request becomes
  /// a BoxServiceException: the http error names the request URL, and that URL
  /// carries the auth token (?auth=...), which must not reach the screen.
  Future<http.Response> _send(Future<http.Response> request, String action) async {
    try {
      return await request.timeout(timeout);
    } on TimeoutException {
      throw BoxServiceException(S.current.firebaseTimeout(timeout.inSeconds, action));
    } on http.ClientException catch (e) {
      throw BoxServiceException(S.current.firebaseClientError(redactSecrets(e.message), action));
    }
  }

  void _check(http.Response response, String action) {
    if (response.statusCode >= 200 && response.statusCode < 300) return;
    if (response.statusCode == 401 || response.statusCode == 403) {
      throw BoxServiceException(S.current.firebaseAccessDenied(action));
    }
    throw BoxServiceException(S.current.firebaseHttpError(response.statusCode, action));
  }

  void close() => _client.close();
}

class BoxServiceException implements Exception {
  BoxServiceException(this.message);
  final String message;

  @override
  String toString() => message;
}
