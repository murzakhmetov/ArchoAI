// r5-15: when a sign-in on the Pi fails, the cloud is asked whether it answers.
// On congested mobile data it can need 4 s; it must get the same 6 s wait as
// when a server is picked, not the 2.5 s of a LAN probe. Both servers are a
// MockClient: no network. Real time (about 4 s).
import 'dart:async';

import 'package:archoai_app/services/backend_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

const _pi = 'http://192.168.1.61:54321';
const _cloud = 'https://abcdefghijklmnop.supabase.co';

http.Response _genuine(http.BaseRequest request) =>
    http.Response('[]', 200, headers: {'content-type': 'application/json; charset=utf-8'}, request: request);

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  Future<BackendService> connectToPi() async {
    final error = await BackendService.instance.initialize({
      'SUPABASE_URL': _pi,
      'SUPABASE_KEY': 'pi-key',
      'SUPABASE_FALLBACK_URL': _cloud,
      'SUPABASE_FALLBACK_KEY': 'cloud-key',
    });
    expect(error, isNull);
    expect(BackendService.instance.active?.url, _pi);
    return BackendService.instance;
  }

  test('a cloud that answers after 4 s is still the failover target', () async {
    SharedPreferences.setMockInitialValues({});
    // The probe at start-up is answered at once; the sign-in check below is slow.
    var slow = false;
    final client = MockClient((request) async {
      if (slow && '${request.url.scheme}://${request.url.host}' == _cloud) {
        await Future<void>.delayed(const Duration(seconds: 4));
      }
      return _genuine(request);
    });

    await http.runWithClient(() async {
      final backend = await connectToPi();
      slow = true;
      final target = await backend.failoverTarget();
      expect(target?.url, _cloud);
    }, () => client);
    addTearDown(() => Supabase.instance.dispose());
  }, timeout: const Timeout(Duration(seconds: 30)));

  test('a cloud that does not answer within 6 s is not a target', () async {
    SharedPreferences.setMockInitialValues({});
    var silent = false;
    final client = MockClient((request) async {
      if (silent && '${request.url.scheme}://${request.url.host}' == _cloud) {
        return Completer<http.Response>().future;
      }
      return _genuine(request);
    });

    await http.runWithClient(() async {
      final backend = await connectToPi();
      silent = true;
      expect(await backend.failoverTarget(), isNull);
    }, () => client);
    addTearDown(() => Supabase.instance.dispose());
  }, timeout: const Timeout(Duration(seconds: 30)));
}
