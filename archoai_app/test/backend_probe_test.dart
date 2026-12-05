// app-8 (start-up part): Auto asks both servers when the app starts. When the
// Pi's LAN address gives no answer (phone on 4G) and the cloud needs 3 s to
// answer (congested network), the app must connect to the cloud, not to the
// Pi that cannot be reached. Both servers are a MockClient: no network. Real
// time (about 3 s): Supabase is connected for real and closed afterwards.
import 'dart:async';

import 'package:archoai_app/services/backend_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _pi = 'http://192.168.1.61:54321';
const _cloud = 'https://abcdefghijklmnop.supabase.co';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('Auto picks the cloud when the Pi gives no answer and the cloud answers after 3 s', () async {
    SharedPreferences.setMockInitialValues({});
    final servers = MockClient((request) async {
      if ('${request.url.scheme}://${request.url.host}' == _cloud) {
        await Future<void>.delayed(const Duration(seconds: 3));
        return http.Response('[]', 200, headers: {'content-type': 'application/json; charset=utf-8'}, request: request);
      }
      return Completer<http.Response>().future; // the Pi: no answer at all
    });

    final error = await http.runWithClient(
      () => BackendService.instance.initialize({
        'SUPABASE_URL': _pi,
        'SUPABASE_KEY': 'pi-key',
        'SUPABASE_FALLBACK_URL': _cloud,
        'SUPABASE_FALLBACK_KEY': 'cloud-key',
      }),
      () => servers,
    );
    addTearDown(() => Supabase.instance.dispose());

    expect(error, isNull);
    expect(BackendService.instance.active?.url, _cloud);
  }, timeout: const Timeout(Duration(seconds: 30)));
}
