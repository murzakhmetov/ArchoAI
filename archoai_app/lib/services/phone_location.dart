import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:geolocator/geolocator.dart';

import '../config/localization.dart';

/// One GPS fix of the phone.
class PhoneFix {
  final double latitude;
  final double longitude;

  /// Horizontal accuracy, metres.
  final double? accuracy;

  const PhoneFix({required this.latitude, required this.longitude, this.accuracy});
}

/// The phone cannot give a position; [message] is shown to the user.
class LocationUnavailable implements Exception {
  LocationUnavailable(this.message);
  final String message;

  @override
  String toString() => message;
}

/// Where the app gets the phone's position; tests pass a fake one.
abstract class PhoneLocationSource {
  /// Asks for the permission when needed. Throws [LocationUnavailable].
  Future<PhoneFix> current();
}

/// GPS through the geolocator plugin.
class GeolocatorLocationSource implements PhoneLocationSource {
  const GeolocatorLocationSource({this.timeLimit = const Duration(seconds: 15)});

  final Duration timeLimit;

  /// A last known fix older than this is not where the phone is now.
  static const Duration maxLastKnownAge = Duration(minutes: 10);

  @override
  Future<PhoneFix> current() async {
    try {
      return await _current();
    } on LocationUnavailable {
      rethrow;
    } on LocationServiceDisabledException {
      throw LocationUnavailable(S.current.locationServiceOff);
    } on PermissionRequestInProgressException {
      throw LocationUnavailable(S.current.locationDenied);
    } on PermissionDeniedException {
      throw LocationUnavailable(S.current.locationDenied);
    } catch (e) {
      debugPrint('Phone location failed: $e');
      throw LocationUnavailable(S.current.locationTimeout);
    }
  }

  Future<PhoneFix> _current() async {
    if (!await Geolocator.isLocationServiceEnabled()) {
      throw LocationUnavailable(S.current.locationServiceOff);
    }
    var permission = await Geolocator.checkPermission();
    if (permission == LocationPermission.denied) {
      permission = await Geolocator.requestPermission();
    }
    if (permission == LocationPermission.deniedForever) {
      throw LocationUnavailable(S.current.locationDeniedForever);
    }
    if (permission == LocationPermission.denied || permission == LocationPermission.unableToDetermine) {
      throw LocationUnavailable(S.current.locationDenied);
    }
    try {
      final p = await Geolocator.getCurrentPosition(
        locationSettings: LocationSettings(accuracy: LocationAccuracy.high, timeLimit: timeLimit),
      );
      return PhoneFix(latitude: p.latitude, longitude: p.longitude, accuracy: p.accuracy);
    } on TimeoutException {
      // Indoors a fresh fix can take long: the last known one is better than none.
      final last = await _lastKnown();
      if (last != null) return last;
      throw LocationUnavailable(S.current.locationTimeout);
    }
  }

  Future<PhoneFix?> _lastKnown() async {
    try {
      final p = await Geolocator.getLastKnownPosition();
      if (p == null || DateTime.now().difference(p.timestamp) > maxLastKnownAge) return null;
      return PhoneFix(latitude: p.latitude, longitude: p.longitude, accuracy: p.accuracy);
    } catch (e) {
      // Not supported on every platform (web).
      debugPrint('Last known position unavailable: $e');
      return null;
    }
  }
}

/// The position, or null on any failure or after [timeout]. Never throws:
/// creating an artifact (which spends AI credits) must not depend on GPS.
/// [timeout] includes the permission dialog, so it is generous; the caller
/// does not wait for it.
Future<PhoneFix?> tryLocate(PhoneLocationSource source, {Duration timeout = const Duration(minutes: 2)}) async {
  try {
    return await source.current().timeout(timeout);
  } catch (e) {
    debugPrint('No phone location: $e');
    return null;
  }
}
