import 'dart:async';

import 'package:flutter/material.dart';
import 'package:intl/intl.dart';

import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/box_data.dart';
import '../../models/demo_readings.dart';
import '../../services/box_readings_service.dart';
import '../../services/backend_service.dart';
import '../../services/redact.dart';
import '../../widgets/demo_badge.dart';
import '../../widgets/metric_card.dart';

const Duration _pollInterval = Duration(seconds: 3);
const Duration _readingsTimeout = Duration(seconds: 10);
const int _historyLimit = 100;
const int _sparklinePoints = 20;

/// A reading older than this is no longer "now": the Box posts every few
/// seconds, so a minute without news means it is off or has no network.
const Duration _readingStaleAfter = Duration(seconds: 60);

/// True when [createdAt] is too old to show as the current value. A time in
/// the future (the phone clock runs behind the server's) counts as fresh.
bool boxReadingIsStale(DateTime createdAt, {DateTime? now}) =>
    (now ?? DateTime.now()).difference(createdAt) > _readingStaleAfter;

/// The line shown under a stale reading, or null while it is fresh. Same
/// wording as the SPIKE tab; a reading from another day also names the date.
String? boxStaleLabel(DateTime createdAt, {DateTime? now}) {
  final at = now ?? DateTime.now();
  if (!boxReadingIsStale(createdAt, now: at)) return null;
  return '${S.current.noFreshData}. ${readingAgeText(createdAt, at)}';
}

/// "Обновлено 5 мин назад" within the hour, else the time of the reading, with
/// the date when it is from another day. A reading ahead of the clock is shown
/// by its time.
String readingAgeText(DateTime createdAt, DateTime at) {
  final age = at.difference(createdAt);
  if (!age.isNegative && age.inMinutes < 60) return S.current.updatedMinutesAgo(age.inMinutes);
  final local = createdAt.toLocal();
  final sameDay = local.year == at.year && local.month == at.month && local.day == at.day;
  // Digits only, so the same patterns serve both languages.
  final time = DateFormat('HH:mm').format(local);
  return sameDay ? S.current.updatedAt(time) : S.current.updatedOnAt(DateFormat('dd.MM').format(local), time);
}

/// The "Box" tab: air temperature and humidity of the Box ESP32 (Supabase).
///
/// Since 1.1.5 the tab has no fan card: the ESP32 switches its fans by its own
/// sensor, with or without a network. FanControlCard and BoxService are kept
/// in the code but nothing shows them.
class BoxTab extends StatefulWidget {
  const BoxTab({super.key, this.active = true, this.readings});

  /// Polls only while the tab is selected.
  final bool active;

  /// Source of the readings; defaults to the Supabase server in use.
  final BoxReadingsSource? readings;

  @override
  State<BoxTab> createState() => _BoxTabState();
}

class _BoxTabState extends State<BoxTab> with WidgetsBindingObserver {
  late final BoxReadingsSource _readings;
  Timer? _timer;
  bool _appResumed = true;

  bool _readingsLoaded = false;
  bool _fetchingReadings = false;
  String? _readingsError;
  List<BoxReading> _history = const [];

  @override
  void initState() {
    super.initState();
    _readings = widget.readings ?? const SupabaseBoxReadings();
    WidgetsBinding.instance.addObserver(this);
  }

  // Polls only while BOX is the selected dashboard tab, the app is in the
  // foreground and TickerMode is on (it is off under a pushed route). The
  // dashboard passes active=false while another bottom-bar tab is shown.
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
    if (_fetchingReadings) return;
    _fetchingReadings = true;
    try {
      // A hung request would block every later poll (_fetchingReadings).
      final rows = await _readings.fetchRecent(limit: _historyLimit).timeout(_readingsTimeout);
      if (!mounted) return;
      setState(() {
        _history = List.unmodifiable(rows);
        _readingsError = null;
        _readingsLoaded = true;
      });
    } catch (e) {
      debugPrint('Box readings failed: $e');
      if (!mounted) return;
      setState(() {
        _readingsError = redactSecrets(e);
        _readingsLoaded = true;
      });
    } finally {
      _fetchingReadings = false;
    }
  }

  List<double> _sparkline(List<BoxReading> history, double Function(BoxReading) pick) {
    final values = history.map(pick).toList();
    return values.length > _sparklinePoints ? values.sublist(values.length - _sparklinePoints) : values;
  }

  @override
  Widget build(BuildContext context) {
    if (!_readingsLoaded) {
      return const Center(child: CircularProgressIndicator(color: AppColors.cyan, strokeWidth: 2.5));
    }
    // Example values (DemoReadings, under an "Example values" line) while the Box sends nothing:
    // no reading, none in the last minute, or the server cannot be read.
    final demo = DemoReadings.enabled &&
        (_readingsError != null || _history.isEmpty || boxReadingIsStale(_history.last.createdAt));
    final shown = demo ? DemoReadings.boxHistory(DateTime.now(), count: _sparklinePoints) : _history;
    final latest = shown.isEmpty ? null : shown.last;
    return RefreshIndicator(
      onRefresh: _refresh,
      color: AppColors.cyan,
      backgroundColor: AppColors.surface,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 100),
        children: [
          if (demo) ...[
            DemoBadge(note: S.current.demoBoxNote),
            const SizedBox(height: 12),
          ] else if (_readingsError != null) ...[
            _ErrorBanner(text: S.current.dataServerNoLink('$_readingsError')),
            const SizedBox(height: 12),
          ],
          if (latest != null) ...[
            if (!demo && boxStaleLabel(latest.createdAt) != null) ...[
              _ErrorBanner(text: boxStaleLabel(latest.createdAt)!),
              const SizedBox(height: 12),
            ],
            // Dimmed while the numbers are old, so they are not read as current.
            Opacity(
              key: demo ? const Key('box-example-readings') : null,
              opacity: !demo && boxReadingIsStale(latest.createdAt) ? 0.45 : 1.0,
              child: Column(
                children: [
                  MetricCard(
                    title: S.current.airTemperature,
                    value: latest.temperature.toStringAsFixed(1),
                    unit: '°C',
                    icon: Icons.thermostat_outlined,
                    accentColor: AppColors.cyan,
                    sparklineData: _sparkline(shown, (r) => r.temperature),
                  ),
                  const SizedBox(height: 12),
                  MetricCard(
                    title: S.current.airHumidity,
                    value: latest.humidity.toStringAsFixed(1),
                    unit: '%',
                    icon: Icons.water_drop_outlined,
                    accentColor: AppColors.mint,
                    sparklineData: _sparkline(shown, (r) => r.humidity),
                  ),
                ],
              ),
            ),
          ] else if (_readingsError == null)
            _NoReadings(serverHost: BackendService.instance.active?.host),
        ],
      ),
    );
  }
}

class _ErrorBanner extends StatelessWidget {
  const _ErrorBanner({required this.text});
  final String text;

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
            child: Text(text, style: const TextStyle(color: AppColors.textSecondary, fontSize: 12)),
          ),
        ],
      ),
    );
  }
}

/// Why the tab can be empty: the readings live only on the server the Box
/// posts to, and the phone may be connected to the other one.
String boxServerHint(String? serverHost) {
  final base = S.current.boxDataLivesOn;
  return serverHost == null || serverHost.isEmpty ? base : '$base${S.current.boxAppIsOn(serverHost)}';
}

class _NoReadings extends StatelessWidget {
  const _NoReadings({this.serverHost});

  /// The server this phone is connected to; null when not known.
  final String? serverHost;

  @override
  Widget build(BuildContext context) {
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 24),
      child: Column(
        children: [
          const Icon(Icons.sensors_off_rounded, color: AppColors.textTertiary, size: 40),
          const SizedBox(height: 12),
          Text(S.current.noBoxData, style: const TextStyle(color: AppColors.textSecondary, fontSize: 15)),
          const SizedBox(height: 6),
          Text(
            S.current.boxWritesTable,
            style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
          ),
          const SizedBox(height: 6),
          Text(
            boxServerHint(serverHost),
            textAlign: TextAlign.center,
            style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
          ),
        ],
      ),
    );
  }
}
