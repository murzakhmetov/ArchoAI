// The chosen language is saved on the device and read again at the next start.
// Nothing saved means Russian, as before. SharedPreferences is the test double
// of the package; a restart is a fresh read of what was saved.
import 'package:archoai_app/config/localization.dart';
import 'package:archoai_app/services/language_service.dart';
import 'package:flutter/material.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:shared_preferences/shared_preferences.dart';

const _key = LanguageService.prefsKey;

void main() {
  TestWidgetsFlutterBinding.ensureInitialized();

  final language = LanguageService.instance;

  /// Starts the app again: the device keeps [saved], the memory is empty.
  Future<void> restart(Map<String, Object> saved) async {
    SharedPreferences.setMockInitialValues({});
    await language.setLocale(const Locale('ru')); // memory back to the default
    SharedPreferences.setMockInitialValues(saved);
    await language.load();
  }

  tearDown(() async {
    SharedPreferences.setMockInitialValues({});
    await language.setLocale(const Locale('ru'));
  });

  test('the storage key is the one the app has always been told to use', () {
    expect(_key, 'app_language');
  });

  test('nothing saved: Russian', () async {
    await restart({});
    expect(language.isRussian, isTrue);
    expect(S.current, isA<RuStrings>());
  });

  test('English saved: English after the restart', () async {
    await restart({_key: 'en'});
    expect(language.isRussian, isFalse);
    expect(language.locale, const Locale('en'));
    expect(S.current, isA<EnStrings>());
  });

  test('Russian saved: Russian', () async {
    await restart({_key: 'ru'});
    expect(language.isRussian, isTrue);
  });

  test('an unknown saved value or a value of another type: Russian', () async {
    await restart({_key: 'de'});
    expect(language.isRussian, isTrue);
    await restart({_key: 5});
    expect(language.isRussian, isTrue);
  });

  test('a choice is saved, and survives a restart', () async {
    SharedPreferences.setMockInitialValues({});
    await language.load();
    expect(language.isRussian, isTrue);

    await language.toggleLanguage(); // the user picks English
    expect(language.isRussian, isFalse);
    final prefs = await SharedPreferences.getInstance();
    expect(prefs.getString(_key), 'en');

    await restart({_key: prefs.getString(_key)!});
    expect(language.isRussian, isFalse, reason: 'English after the restart');

    await language.toggleLanguage(); // and back to Russian
    expect((await SharedPreferences.getInstance()).getString(_key), 'ru');
    await restart({_key: 'ru'});
    expect(language.isRussian, isTrue);
  });

  test('the change reaches the screens at once, before the save is done', () async {
    SharedPreferences.setMockInitialValues({});
    var notified = 0;
    void onChange() => notified++;
    language.addListener(onChange);
    addTearDown(() => language.removeListener(onChange));

    final saving = language.setLocale(const Locale('en'));
    expect(language.isRussian, isFalse);
    expect(notified, 1);
    await saving;

    // The same language again changes and saves nothing.
    await language.setLocale(const Locale('en'));
    expect(notified, 1);
  });
}
