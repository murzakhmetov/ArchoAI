import 'dart:io';

import 'package:archoai_app/config/app_version.dart';
import 'package:flutter_test/flutter_test.dart';

void main() {
  test('Profile shows the version name from pubspec.yaml', () {
    final pubspec = File('pubspec.yaml').readAsStringSync();
    final match = RegExp(r'^version:\s*([0-9]+\.[0-9]+\.[0-9]+)\+[0-9]+\s*$', multiLine: true).firstMatch(pubspec);
    expect(match, isNotNull, reason: 'pubspec.yaml has no "version: x.y.z+n" line');
    expect(appVersion, match!.group(1));
  });
}
