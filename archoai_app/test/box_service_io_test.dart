// app-4 with a real socket: the default IOClient's ClientException names the
// whole request URL, auth token included. The error BoxService throws must
// not. No test binding on purpose: it would replace dart:io HTTP with a fake.
import 'dart:io';

import 'package:archoai_app/services/box_service.dart';
import 'package:flutter_test/flutter_test.dart';

const _token = 'TESTTOKEN-123';

void main() {
  test('a refused connection is reported without the token', () async {
    // A port that was free a moment ago: nothing listens on it.
    final socket = await ServerSocket.bind(InternetAddress.loopbackIPv4, 0);
    final port = socket.port;
    await socket.close();

    final service = BoxService(databaseUrl: 'http://127.0.0.1:$port', authToken: _token);
    addTearDown(service.close);

    Object? error;
    try {
      await service.fetch();
    } catch (e) {
      error = e;
    }
    expect(error, isA<BoxServiceException>());
    expect('$error', isNot(contains(_token)));
  });
}
