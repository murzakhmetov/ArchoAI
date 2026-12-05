import 'package:flutter/foundation.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';

/// Query parameters whose value is a credential: the Firebase DB token
/// (?auth=), Supabase and Google API keys, OAuth tokens and the signatures of
/// signed download links (CloudFront, S3).
final RegExp _secretQueryParam = RegExp(
  r'([?&;](?:auth|apikey|api_key|key|token|access_token|refresh_token|id_token|'
  r'secret|password|signature|policy|key-pair-id|x-amz-credential|'
  r'x-amz-signature|x-amz-security-token)=)[^&#\s"<>]+',
  caseSensitive: false,
);

/// Credentials outside a query string: bearer tokens, JWTs and the key formats
/// of the services the app uses (Supabase, Google, Groq, Tripo).
final List<RegExp> _secretShapes = [
  // Case-sensitive, like the HTTP header: "the bearer of" in a sentence stays.
  RegExp(r'(Bearer\s+)[A-Za-z0-9._~+/=-]{8,}'),
  RegExp(r'eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*'),
  RegExp(r'sb_secret_[A-Za-z0-9_-]+'),
  RegExp(r'AIza[0-9A-Za-z_-]{20,}'),
  RegExp(r'gsk_[A-Za-z0-9]{10,}'),
  RegExp(r'tsk_[A-Za-z0-9_-]{10,}'),
];

/// .env names whose values are secrets.
final RegExp _secretEnvName = RegExp(r'KEY|TOKEN|SECRET|PASSWORD|PASS|AUTH|CREDENTIAL');

/// The text of [value] (an error, usually) without credentials, for anything
/// shown to the user or written to the log. A failed request's error names the
/// whole URL, and the Firebase token travels in that URL (?auth=...).
String redactSecrets(Object? value) {
  var text = '$value';
  for (final secret in _envSecrets()) {
    text = text.replaceAll(secret, '***');
  }
  text = text.replaceAllMapped(_secretQueryParam, (m) => '${m[1]}***');
  for (final shape in _secretShapes) {
    text = text.replaceAllMapped(shape, (m) => m.groupCount > 0 ? '${m[1]}***' : '***');
  }
  return text;
}

/// Secret values loaded from .env, longest first (so that a value containing
/// another one is replaced whole).
List<String> _envSecrets() {
  if (!dotenv.isInitialized) return const [];
  try {
    return [
      for (final entry in dotenv.env.entries)
        // Short values ("1", "true") would replace ordinary words.
        if (_secretEnvName.hasMatch(entry.key.toUpperCase()) && entry.value.trim().length >= 8) entry.value.trim(),
    ]..sort((a, b) => b.length.compareTo(a.length));
  } catch (_) {
    return const [];
  }
}

bool _logsRedacted = false;

/// Makes every debugPrint go through [redactSecrets]. Called once at start-up;
/// further calls do nothing.
void redactLogs() {
  if (_logsRedacted) return;
  _logsRedacted = true;
  final print = debugPrint;
  debugPrint = (String? message, {int? wrapWidth}) =>
      print(message == null ? null : redactSecrets(message), wrapWidth: wrapWidth);
}
