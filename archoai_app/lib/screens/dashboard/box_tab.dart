import 'dart:async';

import 'package:flutter/material.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:intl/intl.dart';

import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/box_data.dart';
import '../../services/box_readings_service.dart';
import '../../services/backend_service.dart';
import '../../services/box_service.dart';
import '../../services/redact.dart';
import '../../widgets/fan_control_card.dart';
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

/// The "Box" tab: air temperature and humidity of the Box ESP32 (Supabase) and
/// its fans (Firebase). The two sources are independent: one failing does not
/// hide the other.
class BoxTab extends StatefulWidget {
  const BoxTab({super.key, this.active = true, this.service, this.readings});

  /// Polls only while the tab is selected.
  final bool active;

  /// Firebase client of the fans; tests pass a fake one.
  final BoxService? service;

  /// Source of the readings; defaults to the Supabase server in use.
  final BoxReadingsSource? readings;

  @override
  State<BoxTab> createState() => _BoxTabState();
}

class _BoxTabState extends State<BoxTab> with WidgetsBindingObserver {
  late final BoxService _service;
  late final bool _ownsService;
  late final BoxReadingsSource _readings;
  Timer? _timer;
  bool _appResumed = true;

  // Readings (Supabase)
  bool _readingsLoaded = false;
  bool _fetchingReadings = false;
  String? _readingsError;
  List<BoxReading> _history = const [];

  // Fans (Firebase)
  bool _fansLoaded = false;
  // True after the first successful answer: until then the card would show
  // defaults, and a tap could send a command built on them.
  bool _fansReady = false;
  bool _fetchingFans = false;
  String? _fansError;
  FanState _fanState = const FanState();
  FanControl _control = const FanControl();
  // A write in flight: polls must not put the old command back on screen.
  bool _writing = false;
  // Bumped on every write; a poll that started before a write drops its control.
  int _controlVersion = 0;

  @override
  void initState() {
    super.initState();
    _ownsService = widget.service == null;
    _service = widget.service ?? BoxService.fromEnv(dotenv.isInitialized ? dotenv.env : const {});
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

  Future<void> _refresh() => Future.wait([_refreshReadings(), _refreshFans()]);

  Future<void> _refreshReadings() async {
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

  Future<void> _refreshFans() async {
    if (_fetchingFans) return;
    _fetchingFans = true;
    final version = _controlVersion;
    final startedDuringWrite = _writing;
    try {
      final snap = await _service.fetch();
      if (!mounted) return;
      setState(() {
        _fanState = snap.state;
        if (!startedDuringWrite && !_writing && version == _controlVersion) {
          _control = snap.control;
        }
        _fansError = null;
        _fansLoaded = true;
        _fansReady = true;
      });
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _fansError = redactSecrets(e);
        _fansLoaded = true;
      });
    } finally {
      _fetchingFans = false;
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
        SnackBar(content: Text(S.current.commandFailed(redactSecrets(e)))),
      );
    } finally {
      if (mounted) setState(() => _writing = false);
    }
  }

  List<double> _sparkline(double Function(BoxReading) pick) {
    final values = _history.map(pick).toList();
    return values.length > _sparklinePoints ? values.sublist(values.length - _sparklinePoints) : values;
  }

  @override
  Widget build(BuildContext context) {
    if (!_readingsLoaded && !_fansLoaded) {
      return const Center(child: CircularProgressIndicator(color: AppColors.cyan, strokeWidth: 2.5));
    }
    final latest = _history.isEmpty ? null : _history.last;
    return RefreshIndicator(
      onRefresh: _refresh,
      color: AppColors.cyan,
      backgroundColor: AppColors.surface,
      child: ListView(
        physics: const AlwaysScrollableScrollPhysics(),
        padding: const EdgeInsets.fromLTRB(20, 8, 20, 100),
        children: [
          if (_readingsError != null) ...[
            _ErrorBanner(text: S.current.dataServerNoLink('$_readingsError')),
            const SizedBox(height: 12),
          ],
          if (latest != null) ...[
            if (boxStaleLabel(latest.createdAt) case final staleLabel?) ...[
              _ErrorBanner(text: staleLabel),
              const SizedBox(height: 12),
            ],
            // Dimmed while the numbers are old, so they are not read as current.
            Opacity(
              opacity: boxReadingIsStale(latest.createdAt) ? 0.45 : 1.0,
              child: Column(
                children: [
                  MetricCard(
                    title: S.current.airTemperature,
                    value: latest.temperature.toStringAsFixed(1),
                    unit: '°C',
                    icon: Icons.thermostat_outlined,
                    accentColor: AppColors.cyan,
                    sparklineData: _sparkline((r) => r.temperature),
                  ),
                  const SizedBox(height: 12),
                  MetricCard(
                    title: S.current.airHumidity,
                    value: latest.humidity.toStringAsFixed(1),
                    unit: '%',
                    icon: Icons.water_drop_outlined,
                    accentColor: AppColors.mint,
                    sparklineData: _sparkline((r) => r.humidity),
                  ),
                ],
              ),
            ),
          ] else if (_readingsLoaded && _readingsError == null)
            _NoReadings(serverHost: BackendService.instance.active?.host)
          else if (!_readingsLoaded)
            const _Loading(),
          const SizedBox(height: 16),
          if (_fansError != null) ...[
            _ErrorBanner(text: S.current.firebaseNoLink('$_fansError')),
            const SizedBox(height: 12),
          ],
          if (_fansReady)
            FanControlCard(
              state: _fanState,
              control: _control,
              busy: _writing,
              onChanged: _sendControl,
            )
          else if (_fansError == null)
            const _Loading(),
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

class _Loading extends StatelessWidget {
  const _Loading();

  @override
  Widget build(BuildContext context) {
    return const Padding(
      padding: EdgeInsets.symmetric(vertical: 24),
      child: Center(
        child: SizedBox(
          width: 22,
          height: 22,
          child: CircularProgressIndicator(color: AppColors.cyan, strokeWidth: 2),
        ),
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
