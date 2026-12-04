// Sign-in and registration when the server in use cannot be reached
// (lib/services/auth_failover.dart), and the texts the app shows for it.
import 'dart:async';
import 'dart:io';

import 'package:archoai_app/services/auth_failover.dart';
import 'package:archoai_app/services/backend_config.dart';
import 'package:archoai_app/services/backend_service.dart';
import 'package:archoai_app/services/language_service.dart';
import 'package:archoai_app/widgets/server_notices.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

const pi = BackendEndpoint(choice: ServerChoice.primary, url: 'http://10.226.234.214:54321', publishableKey: 'pi-key');
const cloud =
    BackendEndpoint(choice: ServerChoice.fallback, url: 'https://abcdefghijklmnop.supabase.co', publishableKey: 'cloud-key');
const cloudFirst = BackendEndpoint(choice: ServerChoice.primary, url: 'https://abcdefghijklmnop.supabase.co', publishableKey: 'cloud-key');
const piSecond = BackendEndpoint(choice: ServerChoice.fallback, url: 'http://10.226.234.214:54321', publishableKey: 'pi-key');

AuthResponse signedIn(String server) => AuthResponse(
      session: Session(
        accessToken: 'token-$server',
        tokenType: 'bearer',
        user: User(id: 'user-$server', appMetadata: const {}, userMetadata: const {}, aud: 'authenticated', createdAt: '2026-12-04T00:00:00Z'),
      ),
    );

AuthResponse waitingForConfirmation() => AuthResponse(
      user: const User(id: 'new-user', appMetadata: {}, userMetadata: {}, aud: 'authenticated', createdAt: '2026-12-04T00:00:00Z'),
    );

final offline = AuthRetryableFetchException(
  message: 'ClientException with SocketException: Software caused connection abort (OS Error: errno = 103)',
);
const wrongPassword = AuthApiException('Invalid login credentials', statusCode: '400', code: 'invalid_credentials');

/// The network calls of one sign-in, with what was asked recorded.
class Calls {
  Calls({
    this.up = const {},
    this.active,
    this.other,
    this.moveError,
    this.throwingProbe = false,
  });

  /// Servers whose check answers.
  final Set<BackendEndpoint> up;

  /// Results of the request on the server in use and on the other one.
  final FutureOr<AuthResponse> Function()? active;
  final FutureOr<AuthResponse> Function()? other;
  final String? moveError;
  final bool throwingProbe;

  final probed = <BackendEndpoint>[];
  int activeCalls = 0;
  final otherCalls = <BackendEndpoint>[];
  final moves = <(BackendEndpoint, Session?, ServerNotice)>[];

  Future<bool> isReachable(BackendEndpoint endpoint) async {
    probed.add(endpoint);
    if (throwingProbe) throw const SocketException('probe failed');
    return up.contains(endpoint);
  }

  Future<AuthResponse> onActive() async {
    activeCalls++;
    final result = active;
    if (result == null) throw StateError('the server in use must not be asked');
    return result();
  }

  Future<AuthResponse> onOther(BackendEndpoint target) async {
    otherCalls.add(target);
    final result = other;
    if (result == null) throw StateError('the other server must not be asked');
    return result();
  }

  Future<String?> moveTo(BackendEndpoint target, Session? session, ServerNotice notice) async {
    moves.add((target, session, notice));
    return moveError;
  }

  Future<AuthResponse> run({
    AuthAction action = AuthAction.signIn,
    BackendEndpoint activeServer = pi,
    BackendEndpoint? otherServer = cloud,
    Duration timeout = authTimeout,
    Duration retryTimeout = lastTryTimeout,
  }) =>
      runWithFailover(
        action: action,
        active: activeServer,
        other: otherServer,
        isReachable: isReachable,
        onActive: onActive,
        onOther: onOther,
        moveTo: moveTo,
        timeout: timeout,
        retryTimeout: retryTimeout,
      );
}

void main() {
  group('one server', () {
    test('signs in as before, without a check', () async {
      final calls = Calls(active: () => signedIn('pi'));
      final response = await calls.run(otherServer: null);
      expect(response.session?.accessToken, 'token-pi');
      expect(calls.probed, isEmpty);
      expect(calls.moves, isEmpty);
    });

    test('a connection error becomes ServerUnreachableException', () async {
      final calls = Calls(active: () => throw offline);
      await expectLater(
        calls.run(otherServer: null),
        throwsA(isA<ServerUnreachableException>().having((e) => e.servers, 'servers', [pi])),
      );
    });

    test('a server that never answers fails after the time limit, not after two minutes', () async {
      final calls = Calls(active: () => Completer<AuthResponse>().future);
      await expectLater(
        calls.run(otherServer: null, timeout: const Duration(milliseconds: 20)),
        throwsA(isA<ServerUnreachableException>().having((e) => e.cause, 'cause', isA<TimeoutException>())),
      );
    });

    test('a wrong password is passed on unchanged', () async {
      final calls = Calls(active: () => throw wrongPassword);
      await expectLater(calls.run(otherServer: null), throwsA(same(wrongPassword)));
    });
  });

  group('two servers, the one in use answers', () {
    test('signs in there and never asks the other server', () async {
      final calls = Calls(up: {pi, cloud}, active: () => signedIn('pi'));
      final response = await calls.run();
      expect(response.session?.accessToken, 'token-pi');
      expect(calls.otherCalls, isEmpty);
      expect(calls.moves, isEmpty);
    });

    test('a wrong password is not retried on the other server', () async {
      final calls = Calls(up: {pi, cloud}, active: () => throw wrongPassword, other: () => signedIn('cloud'));
      await expectLater(calls.run(), throwsA(same(wrongPassword)));
      expect(calls.otherCalls, isEmpty);
      expect(calls.moves, isEmpty);
    });

    test('a connection error during the sign-in moves to the other server', () async {
      final calls = Calls(up: {pi, cloud}, active: () => throw offline, other: () => signedIn('cloud'));
      final response = await calls.run();
      expect(response.session?.accessToken, 'token-cloud');
      expect(calls.otherCalls, [cloud]);
      expect(calls.moves.single.$1, cloud);
      expect(calls.moves.single.$2?.accessToken, 'token-cloud');
      expect(calls.moves.single.$3.kind, ServerNoticeKind.signedIn);
      expect(calls.moves.single.$3.from, pi);
    });

    test('a connection error with the other server down fails without a second try', () async {
      final calls = Calls(up: {pi}, active: () => throw offline);
      await expectLater(
        calls.run(),
        throwsA(isA<ServerUnreachableException>().having((e) => e.servers, 'servers', [pi, cloud])),
      );
      expect(calls.activeCalls, 1);
    });
  });

  group('two servers, the one in use does not answer', () {
    test('the user\'s case: Pi on another network, signs in on the cloud and moves there', () async {
      final calls = Calls(up: {cloud}, other: () => signedIn('cloud'));
      final response = await calls.run();
      expect(response.session?.accessToken, 'token-cloud');
      expect(calls.activeCalls, 0);
      expect(calls.otherCalls, [cloud]);
      final (target, session, notice) = calls.moves.single;
      expect(target, cloud);
      expect(session?.accessToken, 'token-cloud');
      expect((notice.kind, notice.from, notice.to), (ServerNoticeKind.signedIn, pi, cloud));
    });

    test('never sends the password to a plain-HTTP server: moves there and asks to sign in again', () async {
      final calls = Calls(up: {piSecond}, other: () => signedIn('pi'));
      await expectLater(
        calls.run(activeServer: cloudFirst, otherServer: piSecond),
        throwsA(isA<ServerSwitchedException>()
            .having((e) => e.from, 'from', cloudFirst)
            .having((e) => e.to, 'to', piSecond)),
      );
      expect(calls.otherCalls, isEmpty);
      expect(calls.activeCalls, 0);
      final (target, session, notice) = calls.moves.single;
      expect(target, piSecond);
      expect(session, isNull);
      expect(notice.kind, ServerNoticeKind.signInAgain);
    });

    test('the other server refusing the password does not move the app', () async {
      final calls = Calls(up: {cloud}, other: () => throw wrongPassword);
      await expectLater(
        calls.run(),
        throwsA(isA<FailoverAuthException>()
            .having((e) => e.unreachable, 'unreachable', pi)
            .having((e) => e.target, 'target', cloud)
            .having((e) => e.cause, 'cause', same(wrongPassword))),
      );
      expect(calls.moves, isEmpty);
    });

    test('the other server failing too gives ServerUnreachableException', () async {
      final calls = Calls(up: {cloud}, other: () => throw offline);
      await expectLater(
        calls.run(),
        throwsA(isA<ServerUnreachableException>().having((e) => e.servers, 'servers', [pi, cloud])),
      );
      expect(calls.moves, isEmpty);
    });

    test('registration on the other server reports a session or a pending e-mail confirmation', () async {
      final withSession = Calls(up: {cloud}, other: () => signedIn('cloud'));
      await withSession.run(action: AuthAction.signUp);
      expect(withSession.moves.single.$3.kind, ServerNoticeKind.registered);

      final pending = Calls(up: {cloud}, other: waitingForConfirmation);
      final response = await pending.run(action: AuthAction.signUp);
      expect(response.session, isNull);
      expect(pending.moves.single.$2, isNull);
      expect(pending.moves.single.$3.kind, ServerNoticeKind.confirmEmail);
    });

    test('a failed move is reported as unreachable', () async {
      final calls = Calls(up: {cloud}, other: () => signedIn('cloud'), moveError: 'The server is already being switched.');
      await expectLater(calls.run(), throwsA(isA<ServerUnreachableException>()));
    });

    test('neither answers: the server in use is still tried once, briefly', () async {
      final works = Calls(up: {}, active: () => signedIn('pi'));
      expect((await works.run()).session?.accessToken, 'token-pi');
      expect(works.activeCalls, 1);

      final silent = Calls(up: {}, active: () => Completer<AuthResponse>().future);
      await expectLater(
        silent.run(retryTimeout: const Duration(milliseconds: 20)),
        throwsA(isA<ServerUnreachableException>()
            .having((e) => e.servers, 'servers', [pi, cloud])
            .having((e) => e.cause, 'cause', isA<TimeoutException>())),
      );
      expect(silent.otherCalls, isEmpty);
    });

    test('a check that throws counts as "does not answer"', () async {
      final calls = Calls(throwingProbe: true, active: () => throw offline);
      await expectLater(calls.run(), throwsA(isA<ServerUnreachableException>()));
      expect(calls.otherCalls, isEmpty);
    });
  });

  group('endpointToLeaveFor (back in the app)', () {
    Future<BackendEndpoint?> leave(Calls calls, {ServerChoice choice = ServerChoice.auto, BackendEndpoint? other = cloud}) =>
        endpointToLeaveFor(choice: choice, active: pi, other: other, isReachable: calls.isReachable, retryAfter: Duration.zero);

    test('moves when the server in use fails twice and the other answers', () async {
      expect(await leave(Calls(up: {cloud})), cloud);
    });

    test('never leaves a server that answers', () async {
      final calls = Calls(up: {pi, cloud});
      expect(await leave(calls), isNull);
      expect(calls.probed, [pi]);
    });

    test('stays when the server in use answers the second time', () async {
      var first = true;
      Future<bool> flaky(BackendEndpoint e) async {
        if (e == pi) {
          final answer = !first;
          first = false;
          return answer;
        }
        return true;
      }

      expect(
        await endpointToLeaveFor(choice: ServerChoice.auto, active: pi, other: cloud, isReachable: flaky, retryAfter: Duration.zero),
        isNull,
      );
    });

    test('stays when the other server does not answer either', () async {
      expect(await leave(Calls(up: {})), isNull);
    });

    test('only in Auto, and only with two servers', () async {
      expect(await leave(Calls(up: {cloud}), choice: ServerChoice.primary), isNull);
      expect(await leave(Calls(up: {cloud}), choice: ServerChoice.fallback), isNull);
      expect(await leave(Calls(up: {cloud}), other: null), isNull);
    });
  });

  test('isConnectionError tells network failures from refusals', () {
    expect(isConnectionError(offline), isTrue);
    expect(isConnectionError(AuthRetryableFetchException(message: 'bad gateway', statusCode: '502')), isTrue);
    expect(isConnectionError(AuthUnknownException(message: 'empty', originalError: 'x')), isTrue);
    expect(isConnectionError(TimeoutException('slow')), isTrue);
    expect(isConnectionError(const SocketException('no route')), isTrue);
    expect(isConnectionError(http.ClientException('closed')), isTrue);
    expect(isConnectionError(wrongPassword), isFalse);
    expect(isConnectionError(const AuthApiException('Email not confirmed', code: 'email_not_confirmed')), isFalse);
    expect(isConnectionError(StateError('bug')), isFalse);
  });

  test('the cloud gets longer to answer the check than the Pi', () {
    expect(BackendService.probeTimeoutFor(pi), BackendService.probeTimeout);
    expect(BackendService.probeTimeoutFor(cloud), BackendService.httpsProbeTimeout);
    expect(BackendService.httpsProbeTimeout, greaterThan(BackendService.probeTimeout));
  });

  group('texts', () {
    setUp(() => LanguageService.instance.setLocale(const Locale('en')));
    tearDown(() => LanguageService.instance.setLocale(const Locale('ru')));

    test('neither server: names both and explains the Pi only works on its Wi-Fi', () {
      final text = authErrorText(const ServerUnreachableException([pi, cloud]), AuthAction.signIn);
      expect(text, startsWith('Login failed: neither server answers'));
      expect(text, contains('10.226.234.214'));
      expect(text, contains('own Wi-Fi network'));
      expect(text, isNot(contains('Exception')));
    });

    test('the cloud alone gets no Wi-Fi hint', () {
      final text = authErrorText(const ServerUnreachableException([cloud]), AuthAction.signUp);
      expect(text, startsWith('Registration failed: could not reach Supabase Cloud.'));
      expect(text, isNot(contains('Wi-Fi')));
    });

    test('refusals are worded for people', () {
      expect(authErrorText(wrongPassword, AuthAction.signIn), 'Login failed: wrong e-mail or password.');
      expect(
        authErrorText(const FailoverAuthException(unreachable: pi, target: cloud, cause: wrongPassword), AuthAction.signIn),
        allOf(contains('could not reach Raspberry Pi'), contains('register on Supabase Cloud')),
      );
      expect(authErrorText(StateError('x'), AuthAction.signIn), 'Login failed: Bad state: x');
    });

    test('Russian is the default', () {
      LanguageService.instance.setLocale(const Locale('ru'));
      expect(authErrorText(wrongPassword, AuthAction.signIn), 'Не удалось войти: неверный e-mail или пароль.');
      expect(
        serverNoticeText(const ServerNotice(ServerNoticeKind.signedIn, from: pi, to: cloud)),
        'Нет связи с сервером «Raspberry Pi»: вы вошли через сервер «Облако Supabase».',
      );
    });

    testWidgets('the moved app shows the notice once, over the screen it starts on', (tester) async {
      BackendService.instance.postNotice(const ServerNotice(ServerNoticeKind.signedIn, from: pi, to: cloud));
      await tester.pumpWidget(const MaterialApp(home: ServerNotices(child: Scaffold(body: Text('screen')))));
      await tester.pump();
      await tester.pump(const Duration(milliseconds: 750));
      expect(find.text('Could not reach Raspberry Pi, so you are signed in on Supabase Cloud.'), findsOneWidget);
      expect(BackendService.instance.hasNotice, isFalse);
      // Wait out the SnackBar so no timer is left pending.
      await tester.pump(const Duration(seconds: 9));
      await tester.pumpAndSettle();
    });

    test('every notice names both servers', () {
      for (final kind in ServerNoticeKind.values) {
        final text = serverNoticeText(ServerNotice(kind, from: pi, to: cloud));
        expect(text, allOf(contains('Raspberry Pi'), contains('Supabase Cloud')), reason: kind.name);
      }
    });
  });
}
