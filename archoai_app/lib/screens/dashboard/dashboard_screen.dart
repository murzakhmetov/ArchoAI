import 'dart:async';
import 'dart:math' as math;
import 'package:flutter/material.dart';
import '../../widgets/app_logo.dart';
import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/demo_readings.dart';
import '../../models/sensor_data.dart';
import '../../models/sensor_metric.dart';
import '../../services/box_readings_service.dart';
import '../../services/redact.dart';
import '../../services/spike_data_source.dart';
import '../../widgets/demo_badge.dart';
import '../../widgets/metric_card.dart';
import '../chat/ai_chat_screen.dart';
import '../../widgets/glass_card.dart';
import 'box_tab.dart';
import 'metric_detail_screen.dart';

// A reading older than this means the device has stopped reporting.
const Duration _deviceOnlineThreshold = Duration(minutes: 2);

// A reading further ahead of the clock than this is a data or clock error, not
// a live device.
const Duration _clockSkewTolerance = Duration(minutes: 5);

/// True while the newest reading is less than two minutes old. No reading means offline.
bool isDeviceOnline(DateTime? latest, {DateTime? now}) {
  if (latest == null) return false;
  final age = (now ?? DateTime.now()).difference(latest);
  return age >= -_clockSkewTolerance && age < _deviceOnlineThreshold;
}

/// The line shown under an old SPIKE reading, or null while the device is
/// online. SPIKE posts about every 6 s, so it uses the two-minute online
/// window (the BOX tab has its own, shorter one). A reading from another day
/// also names the date.
String? spikeStaleLabel(DateTime createdAt, {DateTime? now}) {
  final at = now ?? DateTime.now();
  if (isDeviceOnline(createdAt, now: at)) return null;
  return '${S.current.noFreshData}. ${readingAgeText(createdAt, at)}';
}

/// How often the realtime stream of the SPIKE readings is opened afresh.
const Duration streamRefreshInterval = Duration(minutes: 30);

/// Spike: the ESP32 monitor (air and soil, Supabase). Box: air temperature and
/// humidity of the box ESP32 (Supabase); its fans run by its own sensor.
enum DashboardTab { spike, box }

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({
    super.key,
    this.visible = true,
    this.boxReadings,
    this.spikeData,
  });

  /// False while another bottom-bar tab is shown: the BOX tab stops polling.
  final bool visible;

  /// Source of the Box readings; tests pass a fake one.
  final BoxReadingsSource? boxReadings;

  /// Source of the SPIKE readings; tests pass a fake one.
  final SpikeDataSource? spikeData;

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  DashboardTab _tab = DashboardTab.spike;
  SpikeDataSource get _spike => widget.spikeData ?? const SupabaseSpikeData();
  SensorData? _latestData;
  List<SensorData> _history = [];
  bool _isLoading = true;
  String? _error;
  StreamSubscription<List<Map<String, dynamic>>>? _sensorSubscription;
  Timer? _clockTimer;
  Timer? _streamRefreshTimer;
  Timer? _resubscribeTimer;
  Timer? _retryTimer;
  bool _pollingLatest = false;
  bool _loadingNow = false;
  int _failedLoads = 0;
  List<SensorData>? _demoHistoryCache;

  /// True while the tab shows example values (DemoReadings) instead of an
  /// empty tab: the SPIKE sends nothing (no reading, none in the last two
  /// minutes, or the server cannot be read). Real readings end it at once.
  bool get _demo =>
      DemoReadings.enabled &&
      !_isLoading &&
      (_error != null || _latestData == null || !isDeviceOnline(_latestData!.createdAt));

  /// The example readings of the last 24 hours, made again once a minute.
  List<SensorData> _demoHistory() {
    final now = DateTime.now();
    final cached = _demoHistoryCache;
    if (cached != null && now.difference(cached.last.createdAt) < DemoReadings.step) return cached;
    return _demoHistoryCache = DemoReadings.spikeHistory(now);
  }

  @override
  void initState() {
    super.initState();
    _loadData();
    // Re-render every 30 s so the "updated x min ago" text ages even when no new
    // reading arrives.
    _clockTimer = Timer.periodic(const Duration(seconds: 30), (_) {
      if (!mounted) return;
      setState(() {});
      _pollLatestIfStale();
    });
    // The Supabase stream builder keeps every row it has seen (and sorts them
    // all on each insert), so a stream left open for days grows without end.
    // Opening a fresh one now and then drops that list; the screen's own
    // history is kept.
    _streamRefreshTimer = Timer.periodic(streamRefreshInterval, (_) {
      if (mounted && _sensorSubscription != null && !_loadingNow && _resubscribeTimer == null) {
        _setupRealtimeStream();
      }
    });
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _streamRefreshTimer?.cancel();
    _resubscribeTimer?.cancel();
    _retryTimer?.cancel();
    _sensorSubscription?.cancel();
    super.dispose();
  }

  // Safety net for a dead realtime channel: fetch the newest reading when the
  // stream has gone quiet.
  Future<void> _pollLatestIfStale() async {
    if (_pollingLatest || isDeviceOnline(_latestData?.createdAt)) return;
    _pollingLatest = true;
    try {
      final latest = await _spike.latest();
      if (!mounted || latest == null) return;
      final current = _latestData;
      if (current == null || latest.createdAt.isAfter(current.createdAt)) {
        setState(() => _latestData = latest);
      }
    } catch (e) {
      debugPrint('Sensor poll failed: $e');
    } finally {
      _pollingLatest = false;
    }
  }

  // The realtime channel closes for good when its internal re-fetch fails, and
  // nothing else would reopen it.
  void _scheduleResubscribe() {
    if (!mounted || _resubscribeTimer != null) return;
    _resubscribeTimer = Timer(const Duration(seconds: 10), () {
      _resubscribeTimer = null;
      if (mounted) _setupRealtimeStream();
    });
  }

  /// Loads the newest reading and the 24-hour history, then starts the
  /// realtime stream. A failed load is tried again by itself, with growing
  /// pauses (5 s, 10 s, 20 s, 40 s, then every minute), so the readings and
  /// the stream come back when the server does, without a tap.
  Future<void> _loadData({bool retry = false}) async {
    if (_loadingNow) return;
    _loadingNow = true;
    _retryTimer?.cancel();
    _retryTimer = null;
    // A retry keeps the error on screen until it has an answer.
    if (!retry) {
      setState(() {
        _isLoading = true;
        _error = null;
      });
    }
    try {
      final latest = await _spike.latest();
      final history = await _spike.history(hours: 24);
      if (!mounted) return;
      _failedLoads = 0;
      setState(() {
        _latestData = latest;
        // Own copy: the realtime stream appends to it.
        _history = List.of(history);
        _error = null;
        _isLoading = false;
      });
      // Start stream only after initial load
      _setupRealtimeStream();
    } catch (e) {
      if (!mounted) return;
      _failedLoads++;
      setState(() {
        // A failed request names its URL; no key or token on screen.
        _error = redactSecrets(e);
        _isLoading = false;
      });
      final pause = math.min(60, 5 << math.min(_failedLoads - 1, 4));
      _retryTimer = Timer(Duration(seconds: pause), () {
        _retryTimer = null;
        if (mounted) _loadData(retry: true);
      });
    } finally {
      _loadingNow = false;
    }
  }

  void _setupRealtimeStream() {
    // Every refresh/retry ends up here: drop the old subscription first, otherwise
    // each one would leave another realtime channel open.
    _sensorSubscription?.cancel();
    _sensorSubscription = _spike.stream().listen(
      (data) {
        if (data.isNotEmpty && mounted) {
          final newLatest = SensorData.fromJson(data.first);
          setState(() {
            // Update latest data
            _latestData = newLatest;

            // Only a new, newer row: the history stays oldest first.
            final last = _history.isEmpty ? null : _history.last;
            if (last == null || (last.id != newLatest.id && !newLatest.createdAt.isBefore(last.createdAt))) {
              _history.add(newLatest);
            }
            // Keep the 24-hour window, not a fixed number of rows: a day of
            // readings every 6 s is some 14 400 rows.
            final cutoff = DateTime.now().subtract(const Duration(hours: 24));
            var aged = 0;
            while (aged < _history.length && _history[aged].createdAt.isBefore(cutoff)) {
              aged++;
            }
            if (aged > 0) _history.removeRange(0, aged);
          });
        }
      },
      onError: (Object error) {
        // Keep the screen alive and show the last known data, then try again.
        debugPrint('Sensor stream error: $error');
        _scheduleResubscribe();
      },
      onDone: _scheduleResubscribe,
    );
  }

  List<double> _extractSparkline(List<SensorData> data, SensorMetric metric) {
    // The newest 20 values, read from the end: the history can hold a whole
    // day (some 14 400 rows) and every card is rebuilt on each new reading.
    final values = <double>[];
    for (var i = data.length - 1; i >= 0 && values.length < 20; i--) {
      final value = metric.valueOf(data[i]);
      if (value != null) values.add(value);
    }
    return values.reversed.toList();
  }

  void _navigateToDetail(SensorMetric metric, List<SensorData> history, {bool demo = false}) {
    // No reading of this metric in the 24 hours (e.g. no soil sensor yet, or
    // the device was off): say so instead of doing nothing.
    if (!history.any((d) => metric.valueOf(d) != null)) {
      ScaffoldMessenger.of(context)
        ..hideCurrentSnackBar()
        ..showSnackBar(SnackBar(content: Text(S.current.noReadings24h)));
      return;
    }

    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => MetricDetailScreen(
          metric: metric,
          // A snapshot: the live list keeps changing under the realtime stream.
          history: List<SensorData>.unmodifiable(history),
          demo: demo,
        ),
      ),
    );
  }

  Widget _buildMetricCard(SensorMetric metric, SensorData latest, List<SensorData> history, bool demo) {
    final value = metric.valueOf(latest);
    return MetricCard(
      title: metric.label,
      value: value == null ? '--' : value.toStringAsFixed(metric.decimals),
      unit: metric.unit,
      icon: metric.icon,
      accentColor: metric.color,
      sparklineData: _extractSparkline(history, metric),
      onTap: () => _navigateToDetail(metric, history, demo: demo),
    );
  }

  Widget _buildSectionHeader(String title, IconData icon) {
    return Padding(
      padding: const EdgeInsets.fromLTRB(4, 8, 4, 12),
      child: Row(
        children: [
          Icon(icon, color: AppColors.textSecondary, size: 14),
          const SizedBox(width: 8),
          Text(
            title.toUpperCase(),
            style: const TextStyle(
              color: AppColors.textSecondary,
              fontSize: 11,
              fontWeight: FontWeight.w700,
              letterSpacing: 1.5,
            ),
          ),
        ],
      ),
    );
  }

  List<Widget> _buildMetricSection(String title, IconData icon, Iterable<SensorMetric> metrics,
      SensorData latest, List<SensorData> history, bool demo) {
    return [
      _buildSectionHeader(title, icon),
      for (final metric in metrics) ...[
        _buildMetricCard(metric, latest, history, demo),
        const SizedBox(height: 12),
      ],
    ];
  }

  /// The metric cards and the summary of [latest] and [history]: the real
  /// readings, or with [demo] the example ones (never dimmed).
  List<Widget> _buildReadings(SensorData latest, List<SensorData> history, {required bool demo}) {
    return [
      // Dimmed while the numbers are old, so they are not read as current
      // (the cards stay tappable).
      Opacity(
        opacity: !demo && spikeStaleLabel(latest.createdAt) != null ? 0.45 : 1.0,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.stretch,
          children: [
            ..._buildMetricSection(
              S.current.airSection,
              Icons.air_rounded,
              SensorMetric.values.where((m) => !m.isSoil),
              latest,
              history,
              demo,
            ),
            const SizedBox(height: 4),
            ..._buildMetricSection(
              S.current.soilSection,
              Icons.grass_rounded,
              SensorMetric.values.where((m) => m.isSoil),
              latest,
              history,
              demo,
            ),
          ],
        ),
      ),
      const SizedBox(height: 4),

      // Summary card
      GlassCard(
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Text(
              S.current.microclimateSummary,
              style: const TextStyle(
                color: AppColors.textSecondary,
                fontSize: 11,
                fontWeight: FontWeight.w600,
                letterSpacing: 1.5,
              ),
            ),
            const SizedBox(height: 16),
            _buildSummaryRow(
              S.current.dataPoints24h,
              '${history.length}',
              AppColors.textPrimary,
            ),
          ],
        ),
      ),
      const SizedBox(height: 100),
    ];
  }

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      body: SafeArea(
        child: Column(
          children: [
            _buildHeader(),
            _buildTabSwitcher(),
            Expanded(
              // IndexedStack keeps the Box tab (and its history) alive while Spike is shown.
              child: IndexedStack(
                index: _tab.index,
                children: [
                  _buildSpikeTab(),
                  BoxTab(
                    active: widget.visible && _tab == DashboardTab.box,
                    readings: widget.boxReadings,
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildHeader() {
    return Padding(
      padding: const EdgeInsets.fromLTRB(24, 24, 24, 12),
      child: Row(
        mainAxisAlignment: MainAxisAlignment.spaceBetween,
        children: [
          Column(
            crossAxisAlignment: CrossAxisAlignment.start,
            children: [
              const AppLogo(height: 30),
              const SizedBox(height: 4),
              Text(
                RU.dashboard.toUpperCase(),
                style: TextStyle(
                  color: AppColors.textSecondary.withValues(alpha: 0.6),
                  fontSize: 10,
                  fontWeight: FontWeight.bold,
                  letterSpacing: 1.2,
                ),
              ),
            ],
          ),
          GestureDetector(
            onTap: () => Navigator.push(
              context,
              MaterialPageRoute(builder: (context) => const AiChatScreen()),
            ),
            child: Container(
              padding: const EdgeInsets.all(10),
              decoration: BoxDecoration(
                color: AppColors.mint.withValues(alpha: 0.1),
                shape: BoxShape.circle,
                border: Border.all(color: AppColors.mint.withValues(alpha: 0.3)),
              ),
              child: const Icon(Icons.psychology_rounded, color: AppColors.mint, size: 22),
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildTabSwitcher() {
    Widget tab(DashboardTab value, String label, IconData icon) {
      final selected = _tab == value;
      return Expanded(
        child: GestureDetector(
          key: Key('dashboard-tab-${value.name}'),
          onTap: () => setState(() => _tab = value),
          child: AnimatedContainer(
            duration: const Duration(milliseconds: 200),
            padding: const EdgeInsets.symmetric(vertical: 10),
            decoration: BoxDecoration(
              color: selected ? AppColors.cyan.withValues(alpha: 0.12) : Colors.transparent,
              borderRadius: BorderRadius.circular(12),
              border: Border.all(
                color: selected ? AppColors.cyan.withValues(alpha: 0.4) : Colors.transparent,
              ),
            ),
            child: Row(
              mainAxisAlignment: MainAxisAlignment.center,
              children: [
                Icon(icon, size: 16, color: selected ? AppColors.cyan : AppColors.textSecondary),
                const SizedBox(width: 6),
                Text(
                  label,
                  style: TextStyle(
                    color: selected ? AppColors.cyan : AppColors.textSecondary,
                    fontSize: 12,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 1.5,
                  ),
                ),
              ],
            ),
          ),
        ),
      );
    }

    return Padding(
      padding: const EdgeInsets.fromLTRB(20, 0, 20, 8),
      child: Container(
        padding: const EdgeInsets.all(4),
        decoration: BoxDecoration(
          color: AppColors.surface,
          borderRadius: BorderRadius.circular(16),
          border: Border.all(color: AppColors.cardBorder),
        ),
        child: Row(
          children: [
            tab(DashboardTab.spike, 'SPIKE', Icons.sensors_rounded),
            const SizedBox(width: 4),
            tab(DashboardTab.box, 'BOX', Icons.inventory_2_outlined),
          ],
        ),
      ),
    );
  }

  Widget _buildSpikeTab() {
    final demo = _demo;
    final demoHistory = demo ? _demoHistory() : null;
    return RefreshIndicator(
      onRefresh: _loadData,
      color: AppColors.cyan,
      backgroundColor: AppColors.surface,
      child: CustomScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        slivers: [
          if (demo)
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(24, 4, 24, 4),
                child: DemoBadge(note: S.current.demoSpikeNote),
              ),
            )
          else if (_latestData != null)
            SliverToBoxAdapter(
              child: Padding(
                padding: const EdgeInsets.fromLTRB(24, 4, 24, 4),
                child: _buildLastUpdateText(),
              ),
            ),
          // Content
          if (_isLoading)
            const SliverFillRemaining(
              child: Center(
                child: CircularProgressIndicator(
                  color: AppColors.cyan,
                  strokeWidth: 2.5,
                ),
              ),
            )
          else if (demoHistory != null)
            SliverPadding(
              key: const Key('spike-example-readings'),
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
              sliver: SliverList(
                delegate: SliverChildListDelegate(_buildReadings(demoHistory.last, demoHistory, demo: true)),
              ),
            )
          else if (_error != null)
            SliverFillRemaining(
              child: Center(
                child: Padding(
                  padding: const EdgeInsets.all(32),
                  child: Column(
                    mainAxisSize: MainAxisSize.min,
                    children: [
                      Icon(
                        Icons.cloud_off_rounded,
                        color: AppColors.textTertiary,
                        size: 48,
                      ),
                      const SizedBox(height: 16),
                      Text(
                        S.current.dataLoadFailed,
                        style: TextStyle(
                          color: AppColors.textSecondary,
                          fontSize: 16,
                          fontWeight: FontWeight.w500,
                        ),
                      ),
                      const SizedBox(height: 8),
                      Text(
                        _error!,
                        style: TextStyle(
                          color: AppColors.textTertiary,
                          fontSize: 12,
                        ),
                        textAlign: TextAlign.center,
                      ),
                      const SizedBox(height: 24),
                      TextButton.icon(
                        onPressed: _loadData,
                        icon: const Icon(Icons.refresh_rounded),
                        label: Text(S.current.retry),
                        style: TextButton.styleFrom(
                          foregroundColor: AppColors.cyan,
                        ),
                      ),
                    ],
                  ),
                ),
              ),
            )
          else if (_latestData == null)
            SliverFillRemaining(
              child: Center(
                child: Column(
                  mainAxisSize: MainAxisSize.min,
                  children: [
                    Icon(
                      Icons.sensors_off_rounded,
                      color: AppColors.textTertiary,
                      size: 48,
                    ),
                    const SizedBox(height: 16),
                    Text(
                      S.current.noSensorData,
                      style: const TextStyle(
                        color: AppColors.textSecondary,
                        fontSize: 16,
                      ),
                    ),
                    const SizedBox(height: 8),
                    Text(
                      S.current.connectDevice,
                      style: const TextStyle(
                        color: AppColors.textTertiary,
                        fontSize: 12,
                      ),
                    ),
                  ],
                ),
              ),
            )
          else
            SliverPadding(
              padding: const EdgeInsets.symmetric(horizontal: 20, vertical: 8),
              sliver: SliverList(
                delegate: SliverChildListDelegate(_buildReadings(_latestData!, _history, demo: false)),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildLastUpdateText() {
    if (_latestData == null) return const SizedBox();
    
    final stale = spikeStaleLabel(_latestData!.createdAt);
    final String timeText;
    if (stale != null) {
      timeText = stale;
    } else if (DateTime.now().difference(_latestData!.createdAt).inSeconds < 60) {
      timeText = S.current.justNow;
    } else {
      timeText = readingAgeText(_latestData!.createdAt, DateTime.now());
    }

    return Text(
      timeText,
      style: TextStyle(
        color: stale != null ? AppColors.textSecondary : AppColors.textTertiary,
        fontSize: 12,
        fontWeight: FontWeight.w500,
      ),
    );
  }

  Widget _buildSummaryRow(String label, String value, Color valueColor) {
    return Row(
      mainAxisAlignment: MainAxisAlignment.spaceBetween,
      children: [
        Text(
          label,
          style: const TextStyle(
            color: AppColors.textSecondary,
            fontSize: 13,
          ),
        ),
        Text(
          value,
          style: TextStyle(
            color: valueColor,
            fontSize: 13,
            fontWeight: FontWeight.w600,
          ),
        ),
      ],
    );
  }
}
