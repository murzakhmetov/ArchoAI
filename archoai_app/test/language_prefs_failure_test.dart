// A SharedPreferences that fails must not stop the app: it starts in Russian,
// and a language chosen while saving fails still applies for this run.
//
// Kept in a file of its own: there is deliberately no SharedPreferences test
// double here, so the plugin is missing and every call to it throws.
import 'package:archoai_app/services/language_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  test('the storage really fails in this file', () async {
    await expectLater(SharedPreferences.getInstance(), throwsA(anything));
  });

  test('a failing storage: start in Russian, and a choice still applies', () async {
    final language = LanguageService.instance;
    await language.load(); // must not throw
    expect(language.isRussian, isTrue);

    await language.setLocale(const Locale('en')); // must not throw either
    expect(language.isRussian, isFalse);

    await language.toggleLanguage();
    expect(language.isRussian, isTrue);
  });
}
