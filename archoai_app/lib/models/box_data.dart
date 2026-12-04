// Data of the "Box" unit: an ESP32 with a DHT sensor and fans.
//
// Readings (air temperature and humidity) go to Supabase, table public.box_data
// (migration 20261203000003): the ESP32 inserts, the app reads.
//
// The fans go through Firebase Realtime Database (the ESP32 firmware must use the
// same names):
//   /box/state    written by the ESP32
//     fan_on       bool, fans are spinning now
//     fan_power    int 0-100, the power the ESP32 applies now
//     mode         "auto" | "manual", the mode the ESP32 runs in now
//     updated_at   int, ms since epoch (the ESP32 sends {".sv": "timestamp"})
//   /box/control  written by the app, read by the ESP32
//     mode         "auto" (ESP32 decides from its own sensor) | "manual"
//     enabled      bool, manual mode only: fans on or off
//     power        int 0-100, manual mode only: fan power in percent

enum FanMode { auto, manual }

FanMode _parseMode(Object? raw) =>
    raw is String && raw.trim().toLowerCase() == 'manual' ? FanMode.manual : FanMode.auto;

double? _parseDouble(Object? raw) {
  if (raw is num) return raw.isFinite ? raw.toDouble() : null;
  if (raw is String) return double.tryParse(raw.trim());
  return null;
}

int _parsePower(Object? raw, {required int fallback}) {
  final value = _parseDouble(raw);
  if (value == null) return fallback;
  return value.round().clamp(0, 100);
}

bool _parseBool(Object? raw, {required bool fallback}) {
  if (raw is bool) return raw;
  if (raw is num) return raw != 0;
  if (raw is String) {
    final v = raw.trim().toLowerCase();
    if (v == 'true' || v == '1' || v == 'on') return true;
    if (v == 'false' || v == '0' || v == 'off') return false;
  }
  return fallback;
}

/// One row of public.box_data.
class BoxReading {
  final int? id;
  final double temperature;
  final double humidity;
  final DateTime createdAt;

  const BoxReading({
    this.id,
    required this.temperature,
    required this.humidity,
    required this.createdAt,
  });

  /// Null for a row without usable values.
  static BoxReading? fromJson(Map<String, dynamic> json) {
    final temperature = _parseDouble(json['temperature']);
    final humidity = _parseDouble(json['humidity']);
    final createdAt = DateTime.tryParse(json['created_at']?.toString() ?? '');
    if (temperature == null || humidity == null || createdAt == null) return null;
    final id = json['id'];
    return BoxReading(
      id: id is num ? id.toInt() : null,
      temperature: temperature,
      humidity: humidity,
      createdAt: createdAt,
    );
  }
}

/// What the ESP32 reports about its fans.
class FanState {
  final bool fanOn;
  final int fanPower;
  final FanMode mode;
  final DateTime? updatedAt;

  const FanState({
    this.fanOn = false,
    this.fanPower = 0,
    this.mode = FanMode.auto,
    this.updatedAt,
  });

  /// Accepts whatever the database returns, including null (empty database).
  factory FanState.fromJson(Object? json) {
    if (json is! Map) return const FanState();
    final updated = _parseDouble(json['updated_at']);
    return FanState(
      fanOn: _parseBool(json['fan_on'], fallback: false),
      fanPower: _parsePower(json['fan_power'], fallback: 0),
      mode: _parseMode(json['mode']),
      updatedAt: updated == null || updated <= 0
          ? null
          : DateTime.fromMillisecondsSinceEpoch(updated.round()),
    );
  }
}

/// What the app asks for. A missing node means auto mode.
class FanControl {
  final FanMode mode;
  final bool enabled;
  final int power;

  const FanControl({this.mode = FanMode.auto, this.enabled = true, this.power = 100});

  factory FanControl.fromJson(Object? json) {
    if (json is! Map) return const FanControl();
    return FanControl(
      mode: _parseMode(json['mode']),
      enabled: _parseBool(json['enabled'], fallback: true),
      power: _parsePower(json['power'], fallback: 100),
    );
  }

  FanControl copyWith({FanMode? mode, bool? enabled, int? power}) => FanControl(
        mode: mode ?? this.mode,
        enabled: enabled ?? this.enabled,
        power: (power ?? this.power).clamp(0, 100),
      );

  Map<String, dynamic> toJson() => {
        'mode': mode.name,
        'enabled': enabled,
        'power': power,
      };
}

/// Both Firebase nodes of one poll.
class FanSnapshot {
  final FanState state;
  final FanControl control;

  const FanSnapshot({required this.state, required this.control});

  factory FanSnapshot.fromJson(Object? json) {
    final map = json is Map ? json : const {};
    return FanSnapshot(
      state: FanState.fromJson(map['state']),
      control: FanControl.fromJson(map['control']),
    );
  }
}
