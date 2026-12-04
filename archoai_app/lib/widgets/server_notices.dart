import 'package:flutter/material.dart';
import 'package:supabase_flutter/supabase_flutter.dart' show AuthException, AuthWeakPasswordException;

import '../services/account_mirror.dart';
import '../services/auth_failover.dart';
import '../services/backend_config.dart';
import '../services/backend_service.dart';
import '../services/language_service.dart';
import 'server_picker.dart';

// The texts of the server move (auth_failover.dart) live here, not in
// config/localization.dart, so this change touches as few shared files as
// possible.
String _t(String ru, String en) => LanguageService.instance.isRussian ? ru : en;

String _name(BackendEndpoint endpoint) => _t('«${serverName(endpoint)}»', serverName(endpoint));

String _label(BackendEndpoint endpoint) => _t('«${serverLabel(endpoint)}»', serverLabel(endpoint));

/// Shows, once, why the app moved to the other server by itself
/// ([BackendService.takeNotice]). Sits right under the MaterialApp, so the
/// notice appears over whichever screen the moved app starts on.
class ServerNotices extends StatefulWidget {
  const ServerNotices({super.key, required this.child});

  final Widget child;

  @override
  State<ServerNotices> createState() => _ServerNoticesState();
}

class _ServerNoticesState extends State<ServerNotices> {
  @override
  void initState() {
    super.initState();
    BackendService.instance.addListener(_showLater);
    _showLater();
  }

  @override
  void dispose() {
    BackendService.instance.removeListener(_showLater);
    super.dispose();
  }

  void _showLater() => WidgetsBinding.instance.addPostFrameCallback((_) => _show());

  void _show() {
    final backend = BackendService.instance;
    if (!mounted || backend.isSwitching || !backend.hasNotice) return;
    final notice = backend.takeNotice()!;
    ScaffoldMessenger.of(context).showSnackBar(SnackBar(
      content: Text(serverNoticeText(notice)),
      duration: const Duration(seconds: 8),
    ));
  }

  @override
  Widget build(BuildContext context) => widget.child;
}

/// One sentence on why the app now runs on [ServerNotice.to].
String serverNoticeText(ServerNotice notice) {
  final from = _name(notice.from);
  final to = _name(notice.to);
  return switch (notice.kind) {
    ServerNoticeKind.movedAway => _t(
        'Нет связи с сервером $from: приложение переключилось на $to.',
        '$from stopped answering, so the app switched to $to.'),
    ServerNoticeKind.signedIn => _t(
        'Нет связи с сервером $from: вы вошли через сервер $to.',
        'Could not reach $from, so you are signed in on $to.'),
    ServerNoticeKind.registered => _t(
        'Нет связи с сервером $from: аккаунт создан на сервере $to, вы вошли.',
        'Could not reach $from, so your account was created on $to and you are signed in.'),
    ServerNoticeKind.confirmEmail => _t(
        'Нет связи с сервером $from: аккаунт создан на сервере $to. Откройте ссылку из письма и войдите.',
        'Could not reach $from, so your account was created on $to. Open the link in the e-mail, then sign in.'),
    ServerNoticeKind.signInAgain => _t(
        'Нет связи с сервером $from: приложение переключилось на $to. Войдите или зарегистрируйтесь ещё раз.',
        'Could not reach $from, so the app switched to $to. Please sign in or register again.'),
  };
}

/// The message the sign-in and registration screens show for [error].
String authErrorText(Object error, AuthAction action) {
  final prefix = switch (action) {
    AuthAction.signIn => _t('Не удалось войти', 'Login failed'),
    AuthAction.signUp => _t('Не удалось зарегистрироваться', 'Registration failed'),
  };
  return '$prefix: ${_reason(error)}';
}

String _reason(Object error) {
  switch (error) {
    case ServerUnreachableException(:final servers):
      final names = servers.map(_label).join(', ');
      final what = servers.length > 1
          ? _t('нет связи ни с одним сервером ($names).', 'neither server answers ($names).')
          : _t('нет связи с сервером $names.', 'could not reach $names.');
      final hint = servers.any(_onlyOnLocalNetwork)
          ? _t(' Raspberry Pi доступен только в своей сети Wi-Fi.',
              ' The Raspberry Pi can only be reached on its own Wi-Fi network.')
          : '';
      return '$what$hint ${_t('Проверьте интернет и попробуйте ещё раз.', 'Check the connection and try again.')}';
    case FailoverAuthException(:final unreachable, :final target, :final cause):
      final from = _name(unreachable);
      final to = _name(target);
      if (AccountMirror.isUnknownAccount(cause)) {
        return _t(
            'нет связи с сервером $from, а сервер $to не принял этот e-mail и пароль. '
                'У каждого сервера свои аккаунты: зарегистрируйтесь на сервере $to '
                'или войдите, когда $from снова будет на связи.',
            'could not reach $from, and $to did not accept this e-mail and password. '
                'Each server has its own accounts: register on $to, or sign in when $from is reachable again.');
      }
      return _t('нет связи с сервером $from. Сервер $to ответил: ', 'could not reach $from. $to answered: ') +
          _authReason(cause);
    case ServerSwitchedException(:final from, :final to):
      return _t('нет связи с сервером ${_name(from)}: приложение переключилось на ${_name(to)}. Попробуйте ещё раз.',
          'could not reach ${_name(from)}, so the app switched to ${_name(to)}. Please try again.');
    case AuthException():
      return _authReason(error);
    default:
      return error.toString();
  }
}

/// A refusal by the server itself.
String _authReason(AuthException e) {
  if (AccountMirror.isUnknownAccount(e)) return _t('неверный e-mail или пароль.', 'wrong e-mail or password.');
  if (e is AuthWeakPasswordException || e.code == 'weak_password') {
    return _t('слишком простой пароль (${e.message}).', 'the password is too weak (${e.message}).');
  }
  return switch (e.code) {
    'email_not_confirmed' => _t('e-mail ещё не подтверждён: откройте ссылку из письма и войдите снова.',
        'the e-mail is not confirmed yet: open the link in the e-mail, then sign in.'),
    'user_already_exists' || 'email_exists' => _t(
        'аккаунт с этим e-mail уже есть, войдите.', 'an account with this e-mail already exists. Sign in instead.'),
    'over_request_rate_limit' || 'over_email_send_rate_limit' => _t(
        'слишком много попыток. Подождите минуту и попробуйте снова.', 'too many attempts. Wait a minute and try again.'),
    'signup_disabled' => _t('регистрация на этом сервере выключена.', 'registration is turned off on this server.'),
    _ => e.message,
  };
}

/// A plain-HTTP address on a private network, like the Pi's 192.168.x.x: it
/// only works on that network.
bool _onlyOnLocalNetwork(BackendEndpoint endpoint) {
  if (endpoint.uri.scheme != 'http') return false;
  final host = endpoint.host.toLowerCase();
  final octets = host.split('.').map(int.tryParse).toList();
  if (octets.length == 4 && octets.every((o) => o != null && o >= 0 && o <= 255)) {
    final a = octets[0]!, b = octets[1]!;
    return a == 10 || (a == 172 && b >= 16 && b <= 31) || (a == 192 && b == 168) || (a == 169 && b == 254);
  }
  return host.endsWith('.local') || !host.contains('.');
}
