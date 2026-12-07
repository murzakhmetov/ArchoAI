import 'package:flutter/material.dart';
import 'package:shared_preferences/shared_preferences.dart';

/// The language of the app (Russian or English). The choice is kept on the
/// device and read again at start-up; nothing saved means Russian.
class LanguageService extends ChangeNotifier {
  LanguageService._();
  static final LanguageService instance = LanguageService._();

  /// SharedPreferences key of the saved language code ('ru' or 'en').
  static const String prefsKey = 'app_language';

  static const Locale _russian = Locale('ru');
  static const Locale _english = Locale('en');

  Locale _locale = _russian;
  Locale get locale => _locale;

  /// Reads the saved language. Call it before runApp. A missing or unknown
  /// value, or a SharedPreferences that fails, leaves the language as it is
  /// (Russian at start-up): the app must start in any case.
  Future<void> load() async {
    try {
      final prefs = await SharedPreferences.getInstance();
      final code = prefs.getString(prefsKey);
      final saved = switch (code) {
        'ru' => _russian,
        'en' => _english,
        _ => null,
      };
      if (saved != null && saved != _locale) {
        _locale = saved;
        notifyListeners();
      }
    } catch (e) {
      debugPrint('Could not read the saved language: $e');
    }
  }

  /// Switches the language at once and then saves it. The returned future
  /// completes when the save has been tried; a failed save is only logged, the
  /// language stays changed for this run.
  Future<void> setLocale(Locale newLocale) async {
    if (_locale == newLocale) return;
    _locale = newLocale;
    notifyListeners();
    try {
      final prefs = await SharedPreferences.getInstance();
      await prefs.setString(prefsKey, newLocale.languageCode);
    } catch (e) {
      debugPrint('Could not save the language: $e');
    }
  }

  bool get isRussian => _locale.languageCode == 'ru';

  Future<void> toggleLanguage() {
    return setLocale(isRussian ? _english : _russian);
  }
}
