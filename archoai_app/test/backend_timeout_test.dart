// app-3: PostgREST has no request timeout by default, so with a server that
// never answers the dashboard and the collection would keep loading for
// minutes. The client BackendService connects must have one.
import 'package:archoai_app/services/backend_service.dart';
import 'package:flutter_test/flutter_test.dart';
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
}
