import 'dart:async';
import 'package:flutter/material.dart';
import 'package:intl/intl.dart';
import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/sensor_data.dart';
import '../../services/box_service.dart';
import '../../services/supabase_service.dart';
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

/// Spike: the existing sensor unit (Supabase). Box: the ESP32 with fans (Firebase).
enum DashboardTab { spike, box }

class DashboardScreen extends StatefulWidget {
  const DashboardScreen({super.key, this.boxService});

  /// Firebase client of the Box tab; tests pass a fake one.
  final BoxService? boxService;

  @override
  State<DashboardScreen> createState() => _DashboardScreenState();
}

class _DashboardScreenState extends State<DashboardScreen> {
  DashboardTab _tab = DashboardTab.spike;
  SensorData? _latestData;
  List<SensorData> _history = [];
  bool _isLoading = true;
  String? _error;
  StreamSubscription<List<Map<String, dynamic>>>? _sensorSubscription;
  Timer? _clockTimer;
  Timer? _resubscribeTimer;
  bool _pollingLatest = false;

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
  }

  @override
  void dispose() {
    _clockTimer?.cancel();
    _resubscribeTimer?.cancel();
    _sensorSubscription?.cancel();
    super.dispose();
  }

  // Safety net for a dead realtime channel: fetch the newest reading when the
  // stream has gone quiet.
  Future<void> _pollLatestIfStale() async {
    if (_pollingLatest || isDeviceOnline(_latestData?.createdAt)) return;
    _pollingLatest = true;
    try {
      final latest = await SupabaseService.instance.getLatestSensorData();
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

  Future<void> _loadData() async {
    setState(() {
      _isLoading = true;
      _error = null;
    });
    setState(() => _isLoading = true);
    try {
      final latest = await SupabaseService.instance.getLatestSensorData();
      final history = await SupabaseService.instance.getSensorDataHistory(hours: 24);
      
      if (mounted) {
        setState(() {
          _latestData = latest;
          _history = history;
          _isLoading = false;
        });
        // Start stream only after initial load
        _setupRealtimeStream();
      }
    } catch (e) {
      if (mounted) {
        setState(() {
          _error = e.toString();
          _isLoading = false;
        });
      }
    }
  }

  void _setupRealtimeStream() {
    // Every refresh/retry ends up here: drop the old subscription first, otherwise
    // each one would leave another realtime channel open.
    _sensorSubscription?.cancel();
    _sensorSubscription = SupabaseService.instance.streamSensorData().listen(
      (data) {
        if (data.isNotEmpty && mounted) {
          final newLatest = SensorData.fromJson(data.first);
          setState(() {
            // Update latest data
            _latestData = newLatest;

            // Only append to history if it's a new record by ID
            if (_history.isEmpty || _history.last.id != newLatest.id) {
              _history.add(newLatest);
              // Keep history limited to last 200 points for performance
              if (_history.length > 200) {
                _history.removeAt(0);
              }
            }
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

  List<double> _extractSparkline(List<SensorData> data, String field) {
    final values = data.map((d) {
      switch (field) {
        case 'temperature':
          return d.temperature;
        case 'humidity':
          return d.humidity;
        case 'air_quality':
          return d.airQuality;
        default:
          return 0.0;
      }
    }).toList();
    if (values.length > 20) {
      return values.sublist(values.length - 20);
    }
    return values;
  }

  void _navigateToDetail(String title, String unit, IconData icon, Color color) {
    if (_history.isEmpty) return;
    
    Navigator.push(
      context,
      MaterialPageRoute(
        builder: (context) => MetricDetailScreen(
          title: title,
          unit: unit,
          icon: icon,
          accentColor: color,
          // A snapshot: the live list keeps changing under the realtime stream.
          history: List<SensorData>.unmodifiable(_history),
        ),
      ),
    );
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
                  BoxTab(active: _tab == DashboardTab.box, service: widget.boxService),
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
              const Text(
                'ARCHO AI',
                style: TextStyle(
                  color: AppColors.textPrimary,
                  fontSize: 20,
                  fontWeight: FontWeight.w900,
                  letterSpacing: 2,
                ),
              ),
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
    return RefreshIndicator(
      onRefresh: _loadData,
      color: AppColors.cyan,
      backgroundColor: AppColors.surface,
      child: CustomScrollView(
        physics: const AlwaysScrollableScrollPhysics(),
        slivers: [
          if (_latestData != null)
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
                        'Ошибка загрузки данных',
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
                        label: const Text('Повторить'),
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
                    const Text(
                      'Нет данных с датчиков',
                      style: TextStyle(
                        color: AppColors.textSecondary,
                        fontSize: 16,
                      ),
                    ),
                    const SizedBox(height: 8),
                    const Text(
                      'Подключите устройство ArchoAI',
                      style: TextStyle(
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
                delegate: SliverChildListDelegate([
                  // Temperature card
                  MetricCard(
                    title: RU.temperature,
                    value: _latestData!.temperature.toStringAsFixed(1),
                    unit: '°C',
                    icon: Icons.thermostat_outlined,
                    accentColor: AppColors.cyan,
                    sparklineData: _extractSparkline(_history, 'temperature'),
                    onTap: () => _navigateToDetail(
                      RU.temperature, '°C', Icons.thermostat_outlined, AppColors.cyan
                    ),
                  ),
                  const SizedBox(height: 12),

                  // Humidity card
                  MetricCard(
                    title: RU.humidity,
                    value: _latestData!.humidity.toStringAsFixed(1),
                    unit: '%',
                    icon: Icons.water_drop_outlined,
                    accentColor: AppColors.mint,
                    sparklineData: _extractSparkline(_history, 'humidity'),
                    onTap: () => _navigateToDetail(
                      RU.humidity, '%', Icons.water_drop_outlined, AppColors.mint
                    ),
                  ),
                  const SizedBox(height: 12),

                  // Air Quality card
                  MetricCard(
                    title: RU.airQuality,
                    value: _latestData!.airQuality.toStringAsFixed(0),
                    unit: 'PPM',
                    icon: Icons.air_rounded,
                    accentColor: AppColors.amber,
                    sparklineData: _extractSparkline(_history, 'air_quality'),
                    onTap: () => _navigateToDetail(
                      RU.airQuality, 'PPM', Icons.air_rounded, AppColors.amber
                    ),
                  ),
                  const SizedBox(height: 16),

                  // Summary card
                  GlassCard(
                    child: Column(
                      crossAxisAlignment: CrossAxisAlignment.start,
                      children: [
                        const Text(
                          'СВОДКА ПО МИКРОКЛИМАТУ',
                          style: TextStyle(
                            color: AppColors.textSecondary,
                            fontSize: 11,
                            fontWeight: FontWeight.w600,
                            letterSpacing: 1.5,
                          ),
                        ),
                        const SizedBox(height: 16),
                        _buildSummaryRow(
                          'Точек данных (24ч)',
                          '${_history.length}',
                          AppColors.textPrimary,
                        ),
                      ],
                    ),
                  ),
                  const SizedBox(height: 100),
                ]),
              ),
            ),
        ],
      ),
    );
  }

  Widget _buildLastUpdateText() {
    if (_latestData == null) return const SizedBox();
    
    final diff = DateTime.now().difference(_latestData!.createdAt);
    String timeText;
    
    if (diff.inSeconds < 60) {
      timeText = 'Только что';
    } else if (diff.inMinutes < 60) {
      timeText = 'Обновлено ${diff.inMinutes} мин назад';
    } else {
      timeText = 'Обновлено в ${DateFormat('HH:mm').format(_latestData!.createdAt.toLocal())}';
    }

    return Text(
      timeText,
      style: const TextStyle(
        color: AppColors.textTertiary,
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
