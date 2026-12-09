import 'dart:math' as math;

import 'box_data.dart';
import 'sensor_data.dart';

/// Example readings for the dashboard while a device sends nothing: the SPIKE
/// and BOX tabs show plausible values (inside the safe ranges, drifting slowly
/// over the day like a real room) instead of an empty tab, under a quiet
/// "Example values" line. They are computed on the phone from the clock alone: never written
/// to a server, never mixed with real readings, and the same minute always
/// gives the same values (the card and its chart agree).
class DemoReadings {
  DemoReadings._();

  /// Off in the tests that check the tabs without readings.
  static bool enabled = true;

  /// One example reading per minute.
  static const Duration step = Duration(minutes: 1);

  // Slow waves with unrelated periods (a day, ~3 h, 41 min, 11 min): the sum
  // stays within [-1, 1] and changes only a little from one minute to the next.
  static double _wave(double minutes, double phase) =>
      0.5 * math.sin(2 * math.pi * minutes / 1440 + phase) +
      0.25 * math.sin(2 * math.pi * minutes / 173 + phase * 2.1) +
      0.15 * math.sin(2 * math.pi * minutes / 41 + phase * 3.7) +
      0.1 * math.sin(2 * math.pi * minutes / 11 + phase * 5.3);

  static double _minutes(DateTime t) => t.millisecondsSinceEpoch / Duration.millisecondsPerMinute;

  static double _round(double value, int decimals) {
    final f = math.pow(10, decimals).toDouble();
    return (value * f).round() / f;
  }

  /// The minute [at] falls in: every reading of the same minute is the same.
  static DateTime _minuteOf(DateTime at) =>
      DateTime.fromMillisecondsSinceEpoch(at.millisecondsSinceEpoch - at.millisecondsSinceEpoch % step.inMilliseconds,
          isUtc: at.isUtc);

  /// The SPIKE monitor (air and soil) at [at].
  static SensorData spikeAt(DateTime at) {
    final time = _minuteOf(at);
    final m = _minutes(time);
    final ppm = _round(560 + 90 * _wave(m, 1.7), 0); // 470..650 ppm, safe below 1000
    return SensorData(
      temperature: _round(20.6 + 0.9 * _wave(m, 0.3), 1), // 19.7..21.5 °C, safe 18..22
      humidity: _round(45 - 3 * _wave(m, 0.3) + 0.8 * _wave(m, 4.1), 0), // 41..49 %, safe 40..50 (DHT11: whole %)
      airQuality: _round(ppm * 0.6, 0), // the raw MQ-135 value; the app shows the ppm
      airPpm: ppm,
      soilTemperature: _round(19.2 + 0.5 * _wave(m - 90, 0.3), 1), // follows the air, later and less
      soilMoisture: _round(41 + 2.5 * _wave(m / 6, 2.9), 1), // drifts slowly, 38.5..43.5 %, safe 20..60
      createdAt: time,
    );
  }

  /// The Box (air temperature and humidity, its fans running) at [at].
  static BoxReading boxAt(DateTime at) {
    final time = _minuteOf(at);
    final m = _minutes(time);
    return BoxReading(
      temperature: _round(22.4 + 0.7 * _wave(m, 2.4), 1), // 21.7..23.1 °C
      humidity: _round(47.5 - 2 * _wave(m, 2.4) + 0.5 * _wave(m, 5.6), 1), // 45..50 %
      createdAt: time,
    );
  }

  /// The SPIKE readings of the last [hours] up to [now], one per minute,
  /// oldest first; the last one is spikeAt(now).
  static List<SensorData> spikeHistory(DateTime now, {int hours = 24}) {
    final last = _minuteOf(now);
    final count = hours * 60;
    return [for (var i = count - 1; i >= 0; i--) spikeAt(last.subtract(step * i))];
  }

  /// The last [count] Box readings up to [now], one per minute, oldest first.
  static List<BoxReading> boxHistory(DateTime now, {int count = 20}) {
    final last = _minuteOf(now);
    return [for (var i = count - 1; i >= 0; i--) boxAt(last.subtract(step * i))];
  }
}
