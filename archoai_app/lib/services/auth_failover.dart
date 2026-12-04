import 'dart:async';
import 'dart:io';

import 'package:http/http.dart' as http;
import 'package:supabase_flutter/supabase_flutter.dart';

import 'account_mirror.dart';
import 'backend_config.dart';

/// Sign-in and registration when the server in use cannot be reached: the
/// phone left the Pi's Wi-Fi (the Pi's address only works there), or one
/// server is down. The other server then takes over, like the scanner does.
///
/// Pure logic with the network calls passed in, so it is unit tested
/// (test/auth_failover_test.dart); SupabaseService wires in the real calls.

/// What the user asked for.
enum AuthAction { signIn, signUp }

/// Longest wait for one sign-in or registration request. Without it a request
/// to an address that is not on this network hangs for about two minutes.
const Duration authTimeout = Duration(seconds: 15);

/// Longest wait for the last try on the server in use when neither server
/// answered [runWithFailover]'s check: long enough for a server that works
/// but fails the check, short enough not to keep the user waiting.
const Duration lastTryTimeout = Duration(seconds: 6);

/// True for failures that say nothing about the account: the server could not
/// be reached, did not answer in time, or did not answer like a Supabase
/// server. gotrue reports a failed request and a 5xx answer as
/// AuthRetryableFetchException, and an answer it cannot read (an empty body, a
/// web page) as AuthUnknownException.
bool isConnectionError(Object error) =>
    error is AuthRetryableFetchException ||
    error is AuthUnknownException ||
    error is TimeoutException ||
    error is SocketException ||
    error is http.ClientException ||
    error is HttpException ||
    error is TlsException;

/// No server answered. [servers] lists the servers tried, the one in use first.
class ServerUnreachableException implements Exception {
  const ServerUnreachableException(this.servers, [this.cause]);

  final List<BackendEndpoint> servers;
  final Object? cause;

  @override
  String toString() => 'ServerUnreachableException(${servers.map((s) => s.url).join(', ')}): $cause';
}

/// The server in use could not be reached and the other server refused the
/// request, for example because it has no account with this e-mail yet.
class FailoverAuthException implements Exception {
  const FailoverAuthException({required this.unreachable, required this.target, required this.cause});

  final BackendEndpoint unreachable;
  final BackendEndpoint target;
  final AuthException cause;

  @override
  String toString() => 'FailoverAuthException(${unreachable.url} -> ${target.url}): $cause';
}

/// The app moved to [to] without sending the password there (a plain-HTTP
/// address, see [AccountMirror.mayReceivePassword]): the user signs in again.
/// The screen that asked is gone by then; the app shows a notice instead.
class ServerSwitchedException implements Exception {
  const ServerSwitchedException({required this.from, required this.to});

  final BackendEndpoint from;
  final BackendEndpoint to;

  @override
  String toString() => 'ServerSwitchedException(${from.url} -> ${to.url})';
}

/// Why the app moved to the other server by itself; shown once afterwards.
enum ServerNoticeKind {
  /// Back in the app, the server in use no longer answered (Auto).
  movedAway,

  /// Signed in on the other server.
  signedIn,

  /// Registered on the other server and signed in there.
  registered,

  /// Registered on the other server, which first wants the e-mail confirmed.
  confirmEmail,

  /// Moved to a plain-HTTP server without the password: sign in again.
  signInAgain,
}

class ServerNotice {
  const ServerNotice(this.kind, {required this.from, required this.to});

  final ServerNoticeKind kind;
  final BackendEndpoint from;
  final BackendEndpoint to;
}

/// Moves the app to [target] for this run. [session], when given, was just
/// created on [target] and is kept for it, so the app starts there signed in.
/// Returns a readable error, or null when the app runs on [target].
typedef MoveToServer = Future<String?> Function(BackendEndpoint target, Session? session, ServerNotice notice);

/// Runs [action] on the server in use ([active]) and, when that server cannot
/// be reached, on [other]:
///
/// * [other] is null (one server): as before, with a time limit.
/// * Both servers are asked at once whether they answer ([isReachable]). The
///   server in use is kept whenever it answers.
/// * Otherwise, when [other] answers, the request goes there through
///   [onOther] (a separate client) and the app moves there with the new
///   session ([moveTo]). The password is only sent to an https server; for a
///   plain-HTTP one the app moves without it and the user signs in again.
/// * When neither answers, the server in use is still tried once, briefly
///   ([retryTimeout]): the check reads one table and may fail on a server
///   whose sign-in works.
///
/// A refusal by the server in use (wrong password, e-mail taken) is never
/// retried on the other server: the account there is a different one.
Future<AuthResponse> runWithFailover({
  required AuthAction action,
  required BackendEndpoint active,
  required BackendEndpoint? other,
  required Future<bool> Function(BackendEndpoint endpoint) isReachable,
  required Future<AuthResponse> Function() onActive,
  required Future<AuthResponse> Function(BackendEndpoint target) onOther,
  required MoveToServer moveTo,
  Duration timeout = authTimeout,
  Duration retryTimeout = lastTryTimeout,
}) async {
  if (other == null) {
    try {
      return await onActive().timeout(timeout);
    } catch (e) {
      if (isConnectionError(e)) throw ServerUnreachableException([active], e);
      rethrow;
    }
  }

  Future<bool> probe(BackendEndpoint e) => isReachable(e).catchError((Object _) => false);
  final activeUp = probe(active);
  final otherUp = probe(other);

  Object? cause;
  final triedActive = await activeUp;
  if (triedActive) {
    try {
      return await onActive().timeout(timeout);
    } catch (e) {
      if (!isConnectionError(e)) rethrow;
      cause = e;
    }
  }

  if (!await otherUp) {
    if (triedActive) throw ServerUnreachableException([active, other], cause);
    try {
      return await onActive().timeout(retryTimeout);
    } catch (e) {
      if (isConnectionError(e)) throw ServerUnreachableException([active, other], e);
      rethrow;
    }
  }

  if (!AccountMirror.mayReceivePassword(other)) {
    final notice = ServerNotice(ServerNoticeKind.signInAgain, from: active, to: other);
    final error = await moveTo(other, null, notice);
    if (error != null) throw ServerUnreachableException([active], cause ?? error);
    throw ServerSwitchedException(from: active, to: other);
  }

  final AuthResponse response;
  try {
    response = await onOther(other).timeout(timeout);
  } catch (e) {
    if (isConnectionError(e)) throw ServerUnreachableException([active, other], e);
    if (e is AuthException) throw FailoverAuthException(unreachable: active, target: other, cause: e);
    rethrow;
  }

  final session = response.session;
  final kind = switch (action) {
    AuthAction.signIn => ServerNoticeKind.signedIn,
    AuthAction.signUp => session == null ? ServerNoticeKind.confirmEmail : ServerNoticeKind.registered,
  };
  final error = await moveTo(other, session, ServerNotice(kind, from: active, to: other));
  if (error != null) throw ServerUnreachableException([active], cause ?? error);
  return response;
}

/// Auto only: when the app comes back and the server in use no longer answers
/// while the other one does, returns the other one; otherwise null. A server
/// that answers is never left, and one failed request is not an outage: the
/// server in use must fail twice, [retryAfter] apart (a phone that wakes up
/// can take a moment to get its Wi-Fi back).
Future<BackendEndpoint?> endpointToLeaveFor({
  required ServerChoice choice,
  required BackendEndpoint? active,
  required BackendEndpoint? other,
  required Future<bool> Function(BackendEndpoint endpoint) isReachable,
  Duration retryAfter = const Duration(seconds: 2),
}) async {
  if (choice != ServerChoice.auto || active == null || other == null) return null;
  Future<bool> probe(BackendEndpoint e) => isReachable(e).catchError((Object _) => false);
  if (await probe(active)) return null;
  await Future<void>.delayed(retryAfter);
  final otherUp = probe(other);
  if (await probe(active)) return null;
  return await otherUp ? other : null;
}
