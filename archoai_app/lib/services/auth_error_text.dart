import '../config/localization.dart';
import 'auth_failover.dart';
import 'backend_service.dart';
import 'redact.dart';

/// Message of a failed sign-in or registration. "No answer from the server"
/// gets a readable hint instead of the raw socket error.
String authErrorText(String prefix, Object error) {
  if (isConnectionError(error)) {
    final host = BackendService.instance.active?.host ?? '';
    return '$prefix: ${S.current.serverNoAnswer(host)}';
  }
  return '$prefix: ${redactSecrets(error)}';
}
