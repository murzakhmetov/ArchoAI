// app-3: PostgREST has no request timeout by default, so with a server that
// never answers the dashboard and the collection would keep loading for
// minutes. The client BackendService connects must have one.
import 'package:archoai_app/services/backend_config.dart';
import 'package:archoai_app/services/backend_service.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';
import 'package:shared_preferences/shared_preferences.dart';
import 'package:supabase_flutter/supabase_flutter.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('the PostgREST client of the connected server gives up after 15 s', () async {
    SharedPreferences.setMockInitialValues({});
    // Nothing is requested here: connecting only builds the client.
    final error = await BackendService.instance.initialize({
      'SUPABASE_URL': 'http://127.0.0.1:9',
      'SUPABASE_PUBLISHABLE_KEY': 'sb_publishable_test',
    });
    addTearDown(() => Supabase.instance.dispose());

    expect(error, isNull);
    expect(Supabase.instance.client.rest.requestTimeout, const Duration(seconds: 15));
  });

  // app-17: a failover sign-in went to the cloud. If the user picked a server
  // meanwhile, the app stays where it is and is not signed in there: that
  // must be an error message, not a silent "success".
  test('useForThisRun reports a server that was changed during the sign-in', () async {
    SharedPreferences.setMockInitialValues({});
    final servers = MockClient((request) async =>
        http.Response('[]', 200, headers: {'content-type': 'application/json'}, request: request));
    await http.runWithClient(() async {
      final service = BackendService.instance;
      final error = await service.initialize({
        'SUPABASE_URL': 'http://192.168.1.61:54321',
        'SUPABASE_KEY': 'pi-key',
        'SUPABASE_FALLBACK_URL': 'https://abcdefghijklmnop.supabase.co',
        'SUPABASE_FALLBACK_KEY': 'cloud-key',
        'SUPABASE_SERVER': 'primary',
      });
      expect(error, isNull);
      final pi = service.config!.primary;
      final cloud = service.config!.fallback!;
      expect(service.active, pi);
      expect(service.choice, ServerChoice.primary);

      // The user forced the Pi while the sign-in on the cloud was running.
      expect(await service.useForThisRun(cloud, from: pi), isNotNull);
      expect(service.active, pi, reason: 'the app stays on the server the user chose');
      // Already on the target: nothing to report.
      expect(await service.useForThisRun(pi, from: pi), isNull);
    }, () => servers);
    addTearDown(() => Supabase.instance.dispose());
  });
}
