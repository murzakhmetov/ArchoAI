import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';

import '../../config/app_colors.dart';
import '../../models/box_data.dart';
import '../../models/sensor_data.dart';
import '../../services/box_service.dart';
import '../../widgets/fan_control_card.dart';
import '../../widgets/metric_card.dart';

const Duration _pollInterval = Duration(seconds: 3);
const int _maxHistory = 200;

/// Adds a reading to [history] unless it repeats the last one. Returns a new list.
List<SensorData> appendBoxReading(List<SensorData> history, BoxTelemetry t) {
  final temperature = t.temperature;
  final humidity = t.humidity;
  if (temperature == null || humidity == null) return history;
  final at = t.updatedAt ?? DateTime.now();
  if (history.isNotEmpty) {
    final last = history.last;
    final sameTime = t.updatedAt != null && last.createdAt == at;
    final sameValues = t.updatedAt == null &&
        last.temperature == temperature &&
        last.humidity == humidity;
    if (sameTime || sameValues) return history;
  }
  final next = [
    ...history,
    SensorData(temperature: temperature, humidity: humidity, airQuality: 0, createdAt: at),
  ];
  return next.length > _maxHistory ? next.sublist(next.length - _maxHistory) : next;
}

/// The "Box" tab: air temperature and humidity from the ESP32 and its fans.
class BoxTab extends StatefulWidget {
  const BoxTab({super.key, this.active = true, this.service});

  /// Polls Firebase only while the tab is on screen.
  final bool active;
  final BoxService? service;

  @override
  State<BoxTab> createState() => _BoxTabState();
}

class _BoxTabState extends State<BoxTab> with WidgetsBindingObserver {
  late final BoxService _service;
  late final bool _ownsService;
  Timer? _timer;
  bool _loading = true;
  bool _fetching = false;
  String? _error;
  BoxTelemetry _telemetry = const BoxTelemetry();
  FanControl _control = const FanControl();
  List<SensorData> _history = const [];
  // A write in flight: polls must not put the old command back on screen.
  bool _writing = false;
  // Bumped on every write; a poll that started before a write drops its control.
  int _controlVersion = 0;
  bool _appResumed = true;

  @override
  void initState() {
    super.initState();
    _ownsService = widget.service == null;
    _service = widget.service ?? BoxService.fromEnv(dotenv.isInitialized ? dotenv.env : const {});
    WidgetsBinding.instance.addObserver(this);
  }

  // Polls only while BOX is the selected dashboard tab, the app is in the
  // foreground and TickerMode is on (it is off under a pushed route). A hidden
  // bottom-bar tab keeps TickerMode on, so the poll continues there.
  @override
  void didChangeDependencies() {
    super.didChangeDependencies();
    _updatePolling();
  }

  @override
  void didUpdateWidget(covariant BoxTab oldWidget) {
    super.didUpdateWidget(oldWidget);
    _updatePolling();
  }

  @override
  void didChangeAppLifecycleState(AppLifecycleState state) {
    _appResumed = state == AppLifecycleState.resumed;
    _updatePolling();
  }

  void _updatePolling() {
    final visible = widget.active && _appResumed && TickerMode.valuesOf(context).enabled;
    if (visible && _timer == null) _start();
    if (!visible && _timer != null) _stop();
  }

  @override
  void dispose() {
    WidgetsBinding.instance.removeObserver(this);
    _stop();
    if (_ownsService) _service.close();
    super.dispose();
  }

  void _start() {
    _timer?.cancel();
    _refresh();
    _timer = Timer.periodic(_pollInterval, (_) => _refresh());
  }

  void _stop() {
    _timer?.cancel();
    _timer = null;
  }

  Future<void> _refresh() async {
    if (_fetching) return;
    _fetching = true;
    final version = _controlVersion;
    final startedDuringWrite = _writing;
    try {
      final snap = await _service.fetch();
      if (!mounted) return;
      setState(() {
        _telemetry = snap.telemetry;
        if (!startedDuringWrite && !_writing && version == _controlVersion) {
          _control = snap.control;
        }
        _history = appendBoxReading(_history, snap.telemetry);
        _error = null;
        _loading = false;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _error = e.toString();
        _loading = false;
      });
    } finally {
      _fetching = false;
    }
  }

  Future<void> _sendControl(FanControl next) async {
    // One write at a time: a second one could be rolled back to a stale value.
    if (_writing) return;
    final previous = _control;
    setState(() {
      _control = next;
      _writing = true;
      _controlVersion++;
    });
    try {
      await _service.setControl(next);
    } catch (e) {
      if (!mounted) return;
      setState(() => _control = previous);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text('Не удалось отправить команду: $e')),
      );
    } finally {
      if (mounted) setState(() => _writing = false);
    }
  }

  List<double> _sparkline(double Function(SensorData) pick) {
    final values = _history.map(pick).toList();
    return values.length > 20 ? values.sublist(values.length - 20) : values;
  }

  @override
  Widget build(BuildContext context) {
    if (_loading) {
      return const Center(child: CircularProgressIndicator(color: AppColors.cyan, strokeWidth: 2.5));
    }
    return RefreshIndicator(
      onRefresh: _refresh,
      color: AppColors.cyan,
      backgroundColor: AppColors.surface,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 100),
        children: [
          if (_error != null) ...[
            _ErrorBanner(message: _error!),
            const SizedBox(height: 12),
          ],
          if (_telemetry.hasReadings) ...[
            MetricCard(
              title: 'Температура воздуха',
              value: _telemetry.temperature!.toStringAsFixed(1),
              unit: '°C',
              icon: Icons.thermostat_outlined,
              accentColor: AppColors.cyan,
              sparklineData: _sparkline((d) => d.temperature),
            ),
            const SizedBox(height: 12),
            MetricCard(
              title: 'Влажность',
              value: _telemetry.humidity!.toStringAsFixed(1),
              unit: '%',
              icon: Icons.water_drop_outlined,
              accentColor: AppColors.mint,
              sparklineData: _sparkline((d) => d.humidity),
            ),
          ] else if (_error == null)
            const _NoReadings(),
          const SizedBox(height: 16),
          FanControlCard(
            telemetry: _telemetry,
            control: _control,
            busy: _writing,
            onChanged: _sendControl,
          ),
        ],
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.message});
  final String message;

  @override
  Widget build(BuildContext context) {
    return Container(
      padding: const EdgeInsets.all(12),
      decoration: BoxDecoration(
        color: AppColors.surface,
        borderRadius: BorderRadius.circular(12),
        border: Border.all(color: AppColors.cardBorder),
      ),
      child: Row(
        children: [
          const Icon(Icons.cloud_off_rounded, color: AppColors.textTertiary, size: 20),
          const SizedBox(width: 10),
          Expanded(
            child: Text(
              'Нет связи с Firebase: $message',
              style: const TextStyle(color: AppColors.textSecondary, fontSize: 12),
            ),
          ),
        ],
      ),
    );
  }
}

class _NoReadings extends StatelessWidget {
  const _NoReadings();

  @override
  Widget build(BuildContext context) {
    return const Padding(
      padding: EdgeInsets.symmetric(vertical: 24),
      child: Column(
        children: [
          Icon(Icons.sensors_off_rounded, color: AppColors.textTertiary, size: 40),
          SizedBox(height: 12),
          Text('Нет данных с ESP32 (Box)', style: TextStyle(color: AppColors.textSecondary, fontSize: 15)),
          SizedBox(height: 6),
          Text(
            'ESP32 пишет показания в /box/telemetry',
            style: TextStyle(color: AppColors.textTertiary, fontSize: 12),
          ),
        ],
      ),
    );
  }
}
