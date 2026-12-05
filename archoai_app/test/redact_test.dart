// redactSecrets and the log filter (app-4): error texts and logs never carry a
// token, an API key or a credential from a URL.
import 'package:archoai_app/services/redact.dart';
import 'package:flutter/foundation.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;

void main() {
  group('redactSecrets', () {
    test('the Firebase auth token in a request URL', () {
      final error = http.ClientException(
        'Connection failed',
        Uri.parse('https://db.example/box.json?auth=TESTTOKEN-123'),
      );
      final text = redactSecrets(error);
      expect(text, isNot(contains('TESTTOKEN-123')));
      expect(text, contains('Connection failed'), reason: 'the useful part stays');
      expect(text, contains('auth=***'));
    });

    test('credentials in any query parameter position and case', () {
      const raw = 'wss://x.example/realtime/v1/websocket?vsn=1.0.0&apikey=sb_publishable_ABCDEFGH&log=1 '
          'https://cdn.example/m.glb?Policy=PPP111&Signature=SSS222&Key-Pair-Id=KKK333 '
          'https://g.example/v1/models?key=GGG444#frag '
          'https://s.example/x?X-Amz-Credential=AAA555&X-Amz-Signature=BBB666&access_token=CCC777';
      final text = redactSecrets(raw);
      for (final secret in ['ABCDEFGH', 'PPP111', 'SSS222', 'KKK333', 'GGG444', 'AAA555', 'BBB666', 'CCC777']) {
        expect(text, isNot(contains(secret)), reason: secret);
      }
      expect(text, contains('vsn=1.0.0'));
      expect(text, contains('log=1'));
    });

    test('bearer tokens and key-shaped strings', () {
      const jwt = 'eyJhbGciOiJIUzI1NiJ9.eyJyb2xlIjoic2VydmljZV9yb2xlIn0.c2lnbmF0dXJlLXZhbHVl';
      final text = redactSecrets(
        'Authorization: Bearer abc.def-123 | $jwt | sb_secret_0123456789abcdef | '
        'AIzaSyA0123456789abcdefghijklmnopqrstu | gsk_0123456789abcdefghijkl | tsk_0123456789abcdefghijkl',
      );
      for (final secret in [
        'abc.def-123',
        jwt,
        'sb_secret_0123456789abcdef',
        'AIzaSyA0123456789abcdefghijklmnopqrstu',
        'gsk_0123456789abcdefghijkl',
        'tsk_0123456789abcdefghijkl',
      ]) {
        expect(text, isNot(contains(secret)), reason: secret);
      }
    });

    test('the secret values of .env wherever they appear', () {
      dotenv.testLoad(fileInput: 'FIREBASE_DB_AUTH=plainSecretValue42\nGROQ_API_KEY=\nSUPABASE_URL=http://pi.test');
      addTearDown(() => dotenv.testLoad(fileInput: ''));
      final text = redactSecrets('denied for plainSecretValue42 at http://pi.test');
      expect(text, isNot(contains('plainSecretValue42')));
      expect(text, contains('http://pi.test'), reason: 'addresses are not secrets');
    });

    test('ordinary error texts are left alone', () {
      const plain = 'Firebase: HTTP 503 (read), retry in 5 s; https://db.example/box.json';
      expect(redactSecrets(plain), plain);
      expect(redactSecrets('The bearer of the amphora: museum'), 'The bearer of the amphora: museum');
      expect(redactSecrets(null), 'null');
    });
  });

  test('redactLogs makes every debugPrint go through redactSecrets', () {
    final printed = <String?>[];
    final original = debugPrint;
    debugPrint = (String? message, {int? wrapWidth}) => printed.add(message);
    addTearDown(() => debugPrint = original);

    redactLogs();
    redactLogs(); // a second call must not wrap twice
    debugPrint('Box poll failed: ClientException: Connection failed, uri=https://db.example/box.json?auth=TOK-9');

    expect(printed.single, isNot(contains('TOK-9')));
    expect(printed.single, contains('Connection failed'));
  });
}
