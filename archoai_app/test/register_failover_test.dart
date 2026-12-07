// r5-16: the Pi is down, Auto is on, and the user registers. The account is
// created on the cloud, which needs e-mail confirmation, so the answer has no
// session. The app must NOT switch servers then: the switch rebuilds the whole
// screen tree, and the register screen with its "check your e-mail" message
// would be gone. Both servers are a MockClient: no network.
import 'dart:convert';

import 'package:archoai_app/services/backend_service.dart';
import 'package:archoai_app/services/supabase_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _pi = 'http://192.168.1.61:54321';
const _cloud = 'https://abcdefghijklmnop.supabase.co';

http.Response _json(http.BaseRequest request, Object body) =>
    http.Response(jsonEncode(body), 200, headers: {'content-type': 'application/json'}, request: request);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('a sign-up that needs e-mail confirmation does not switch the server', () async {
    SharedPreferences.setMockInitialValues({});
    BackendService.mirrorAccounts = false;
    addTearDown(() => BackendService.mirrorAccounts = true);
    var piDown = false;
    final signUpHosts = <String>[];
    final client = MockClient((request) async {
      final host = '${request.url.scheme}://${request.url.host}';
      if (request.url.path.endsWith('/auth/v1/signup')) {
        signUpHosts.add(host);
        if (host != _cloud) throw http.ClientException('No route to host', request.url);
        // E-mail confirmation on: the user is created, there is no session.
        return _json(request, {
          'id': '00000000-0000-0000-0000-000000000001',
          'aud': 'authenticated',
          'email': 'reader@example.com',
          'created_at': '2026-12-06T00:00:00Z',
          'app_metadata': <String, dynamic>{},
          'user_metadata': <String, dynamic>{},
        });
      }
      // The sensor_data probe: the Pi answers until it "goes down" below.
      if (host != _cloud && piDown) throw http.ClientException('No route to host', request.url);
      return _json(request, <Object>[]);
    });

    await http.runWithClient(() async {
      final backend = BackendService.instance;
      expect(
        await backend.initialize({
          'SUPABASE_URL': _pi,
          'SUPABASE_KEY': 'pi-key',
          'SUPABASE_FALLBACK_URL': _cloud,
          'SUPABASE_FALLBACK_KEY': 'cloud-key',
        }),
        isNull,
      );
      final pi = backend.active!;
      expect(pi.url, _pi);

      piDown = true;
      final response = await SupabaseService.instance.signUp('reader@example.com', 'not-a-real-password');

      expect(response.session, isNull);
      expect(response.user?.email, 'reader@example.com');
      expect(signUpHosts, contains(_cloud), reason: 'the account was created on the cloud');
      expect(backend.active, pi, reason: 'the app stays on its server, so the register screen can answer');
      expect(backend.isSwitching, isFalse);
    }, () => client);
    addTearDown(() => Supabase.instance.dispose());
  }, timeout: const Timeout(Duration(seconds: 20)));
}
