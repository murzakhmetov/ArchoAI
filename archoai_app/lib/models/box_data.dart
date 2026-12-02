// Data of the "Box" unit: an ESP32 with a DHT sensor and fans, synced through
// Firebase Realtime Database.
//
// Database layout (the ESP32 firmware must use the same names):
//   /box/telemetry  written by the ESP32
//     temperature  number, °C
//     humidity     number, %
//     fan_on       bool, fans are spinning now
//     fan_power    int 0-100, the power the ESP32 applies now
//     mode         "auto" | "manual", the mode the ESP32 runs in now
//     updated_at   int, ms since epoch (the ESP32 sends {".sv": "timestamp"})
//   /box/control    written by the app, read by the ESP32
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

/// What the ESP32 reports: its sensor readings and the real fan state.
class BoxTelemetry {
  final double? temperature;
  final double? humidity;
  final bool fanOn;
  final int fanPower;
  final FanMode mode;
  final DateTime? updatedAt;

  const BoxTelemetry({
    this.temperature,
    this.humidity,
    this.fanOn = false,
    this.fanPower = 0,
    this.mode = FanMode.auto,
    this.updatedAt,
  });

  /// Accepts whatever the database returns, including null (empty database).
  factory BoxTelemetry.fromJson(Object? json) {
    if (json is! Map) return const BoxTelemetry();
    final updated = _parseDouble(json['updated_at']);
    return BoxTelemetry(
      temperature: _parseDouble(json['temperature']),
      humidity: _parseDouble(json['humidity']),
      fanOn: _parseBool(json['fan_on'], fallback: false),
      fanPower: _parsePower(json['fan_power'], fallback: 0),
      mode: _parseMode(json['mode']),
      updatedAt: updated == null || updated <= 0
          ? null
          : DateTime.fromMillisecondsSinceEpoch(updated.round()),
    );
  }

  bool get hasReadings => temperature != null && humidity != null;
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

/// Both nodes of one poll.
class BoxSnapshot {
  final BoxTelemetry telemetry;
  final FanControl control;

  const BoxSnapshot({required this.telemetry, required this.control});

  factory BoxSnapshot.fromJson(Object? json) {
    final map = json is Map ? json : const {};
    return BoxSnapshot(
      telemetry: BoxTelemetry.fromJson(map['telemetry']),
      control: FanControl.fromJson(map['control']),
    );
  }
}
