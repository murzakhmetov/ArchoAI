import 'dart:math' as math;
import 'package:flutter/material.dart';
import 'package:fl_chart/fl_chart.dart';
import 'package:intl/intl.dart';
import 'package:shimmer/shimmer.dart';
import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/sensor_data.dart';
import '../../models/sensor_metric.dart';
import '../../widgets/glass_card.dart';
import '../../services/ai_service.dart';
import '../../widgets/demo_badge.dart';

/// Y-axis bounds and grid step of a metric chart.
class ChartRange {
  final double minY;
  final double maxY;
  final double interval;

  const ChartRange({
    required this.minY,
    required this.maxY,
    required this.interval,
  });
}

// Readings beyond this are sensor garbage; they must not stretch the axis or overflow
// the maths below (the chart clips such a point instead).
const double _maxPlausibleReading = 1e12;

/// Picks Y bounds that cover every plotted value and the safe zone, with about 10%
/// padding. The bounds are rounded out to a round grid step so the axis labels stay
/// clean whatever the data range is. [floor] keeps the axis above a physical minimum
/// (0 PPM, 0 % humidity). NaN, infinite and absurdly large readings are ignored.
ChartRange computeChartRange(
  Iterable<double> values, {
  required double safeMin,
  required double safeMax,
  double? floor,
}) {
  var low = math.min(safeMin, safeMax);
  var high = math.max(safeMin, safeMax);
  for (final v in values) {
    if (!v.isFinite || v.abs() > _maxPlausibleReading) continue;
    low = math.min(low, v);
    high = math.max(high, v);
  }

  final double span = high - low;
  // A collapsed range (no spread at all) still needs some room to draw in.
  final double pad = span > 0 ? span * 0.1 : 1.0;
  var minY = low - pad;
  var maxY = high + pad;
  if (floor != null && minY < floor) minY = floor;

  final double interval = _niceInterval(maxY - minY);
  minY = (minY / interval).floorToDouble() * interval;
  maxY = (maxY / interval).ceilToDouble() * interval;
  if (floor != null && minY < floor) minY = floor;

  return ChartRange(minY: minY, maxY: maxY, interval: interval);
}

// About four steps across the span, snapped to 1, 2 or 5 times a power of ten.
double _niceInterval(double span) {
  final double raw = span / 4;
  final double magnitude = math.pow(10, (math.log(raw) / math.ln10).floor()).toDouble();
  final double fraction = raw / magnitude;
  final double nice = fraction < 1.5 ? 1 : (fraction < 3 ? 2 : (fraction < 7 ? 5 : 10));
  return nice * magnitude;
}

/// One reading on the detail chart.
typedef ChartPoint = ({DateTime time, double value});

/// At most [maxPoints] of [points] (oldest first), for drawing. A day of
/// readings every 6 s is some 14 400 points: far more than a phone screen can
/// show, and slow to draw. The rest is cut into equal runs, and each run keeps
/// its lowest and its highest reading, so spikes and dips stay visible. The
/// first and the newest reading are always kept. Only input points come out:
/// nothing is averaged or made up.
List<ChartPoint> thinForChart(List<ChartPoint> points, {int maxPoints = 300}) {
  if (points.length <= maxPoints || maxPoints < 4) return points;
  final inner = points.length - 2;
  final runs = (maxPoints - 2) ~/ 2;
  final kept = <ChartPoint>[points.first];
  for (var r = 0; r < runs; r++) {
    final start = 1 + r * inner ~/ runs;
    final end = 1 + (r + 1) * inner ~/ runs;
    if (start >= end) continue;
    var low = start, high = start;
    for (var i = start + 1; i < end; i++) {
      if (points[i].value < points[low].value) low = i;
      if (points[i].value > points[high].value) high = i;
    }
    // In time order.
    if (low != high) kept.add(points[low < high ? low : high]);
    kept.add(points[low < high ? high : low]);
  }
  kept.add(points.last);
  return kept;
}

/// Minutes between two labels of the time axis: a round step that gives at
/// most four steps across [spanMinutes].
double _labelStepMinutes(double spanMinutes) {
  const steps = [1, 2, 5, 10, 15, 30, 60, 120, 180, 360, 720, 1440];
  for (final step in steps) {
    if (spanMinutes / step <= 4) return step.toDouble();
  }
  return 1440;
}

/// "20 min", "1 h 23 min" or "24 hours", for the AI prompt.
String _englishSpan(Duration span) {
  if (span >= const Duration(hours: 23, minutes: 30)) return '24 hours';
  final minutes = span.inMinutes < 1 ? 1 : span.inMinutes;
  final h = minutes ~/ 60, m = minutes % 60;
  if (h == 0) return '$m min';
  return m == 0 ? '$h h' : '$h h $m min';
}

class MetricDetailScreen extends StatefulWidget {
  final SensorMetric metric;
  final List<SensorData> history;

  /// The history is the example one (DemoReadings): an "Example values"
  /// label in the bar, and the AI is told so.
  final bool demo;

  const MetricDetailScreen({
    super.key,
    required this.metric,
    required this.history,
    this.demo = false,
  });

  String get title => metric.label;
  String get unit => metric.unit;
  IconData get icon => metric.icon;
  Color get accentColor => metric.color;

  @override
  State<MetricDetailScreen> createState() => _MetricDetailScreenState();
}

class _MetricDetailScreenState extends State<MetricDetailScreen> {
  final AiService _aiService = AiService();
  String? _aiInsight;
  bool _isLoadingAi = true;

  // The chart's "now": x is the time before it, in minutes.
  final DateTime _now = DateTime.now();

  // Only the rows that have this reading: older rows have no soil values.
  late final List<SensorData> _points =
      widget.history.where((d) => widget.metric.valueOf(d) != null).toList();

  // What the chart draws: the readings at their real time, thinned out for a
  // long history. A NaN/infinite value would crash the chart painter.
  late final List<ChartPoint> _chartPoints = thinForChart([
    for (final d in _points)
      if (widget.metric.valueOf(d)!.isFinite) (time: d.createdAt, value: widget.metric.valueOf(d)!),
  ]);

  double _minutesFromNow(DateTime time) => time.difference(_now).inMicroseconds / Duration.microsecondsPerMinute;

  /// How far back the readings go, from the oldest one to now.
  Duration _spanOf(Iterable<DateTime> times) {
    DateTime? oldest;
    for (final t in times) {
      if (oldest == null || t.isBefore(oldest)) oldest = t;
    }
    return oldest == null || oldest.isAfter(_now) ? Duration.zero : _now.difference(oldest);
  }

  @override
  void initState() {
    super.initState();
    _fetchAiInsight();
  }

  Future<void> _fetchAiInsight() async {
    setState(() => _isLoadingAi = true);
    
    final Map<String, dynamic> summary = {};
    for (final m in SensorMetric.values) {
      final List<double> vals = widget.history.map(m.valueOf).whereType<double>().toList();

      if (vals.isNotEmpty) {
        final avg = vals.reduce((a, b) => a + b) / vals.length;
        final max = vals.reduce((a, b) => a > b ? a : b);
        summary['${m.englishName} (${m.unit})'] =
            'Current: ${vals.last}, Avg: ${avg.toStringAsFixed(1)}, Peak: $max';
      }
    }

    // The real period: a short history must not be called "the last 24 hours".
    final readings = widget.history.length;
    final insight = await _aiService.getComprehensiveInsight(
      targetMetric: widget.metric.englishName,
      allMetricsSummary: summary,
      period: 'the last ${_englishSpan(_spanOf(widget.history.map((d) => d.createdAt)))} '
          '($readings ${readings == 1 ? 'reading' : 'readings'})'
          '${widget.demo ? ' (example values generated by the app: the sensor sends no data right now)' : ''}',
    );

    if (mounted) {
      setState(() {
        _aiInsight = insight;
        _isLoadingAi = false;
      });
    }
  }

  void _showAiAdviserChat() {
    showModalBottomSheet(
      context: context,
      isScrollControlled: true,
      backgroundColor: Colors.transparent,
      builder: (context) => Container(
        height: MediaQuery.of(context).size.height * 0.7,
        decoration: BoxDecoration(
          color: AppColors.surface,
          borderRadius: const BorderRadius.vertical(top: Radius.circular(32)),
          border: Border.all(color: widget.accentColor.withValues(alpha: 0.1)),
        ),
        padding: const EdgeInsets.all(24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Center(
              child: Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: AppColors.textTertiary.withValues(alpha: 0.3),
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
            ),
            const SizedBox(height: 24),
            Row(
              children: [
                Container(
                  padding: const EdgeInsets.all(12),
                  decoration: BoxDecoration(
                    color: widget.accentColor.withValues(alpha: 0.1),
                    shape: BoxShape.circle,
                  ),
                  child: Icon(Icons.psychology_outlined, color: widget.accentColor, size: 28),
                ),
                const SizedBox(width: 16),
                Column(
                  crossAxisAlignment: CrossAxisAlignment.start,
                  children: [
                    Text(
                      RU.globalAiChat,
                      style: const TextStyle(
                        color: AppColors.textPrimary,
                        fontSize: 18,
                        fontWeight: FontWeight.w800,
                        letterSpacing: 1.5,
                      ),
                    ),
                    const Text(
                      'Gemini 3.1 Flash-Lite Engine',
                      style: TextStyle(
                        color: AppColors.mint,
                        fontSize: 10,
                        fontWeight: FontWeight.w600,
                      ),
                    ),
                  ],
                ),
              ],
            ),
            const SizedBox(height: 32),
            Expanded(
              child: SingleChildScrollView(
                child: Text(
                  _aiInsight ?? S.current.aiThinking,
                  style: const TextStyle(
                    color: AppColors.textPrimary,
                    fontSize: 15,
                    height: 1.6,
                  ),
                ),
              ),
            ),
            const SizedBox(height: 24),
            SizedBox(
              width: double.infinity,
              child: ElevatedButton(
                onPressed: () => Navigator.pop(context),
                style: ElevatedButton.styleFrom(
                  backgroundColor: widget.accentColor,
                  foregroundColor: Colors.black,
                  padding: const EdgeInsets.symmetric(vertical: 16),
                  shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
                  elevation: 0,
                ),
                child: Text(S.current.acknowledge, style: const TextStyle(fontWeight: FontWeight.w800)),
              ),
            ),
            SizedBox(height: MediaQuery.of(context).padding.bottom),
          ],
        ),
      ),
    );
  }

  @override
  Widget build(BuildContext context) {
    final List<double> values = _points.map((d) => widget.metric.valueOf(d)!).toList();

    final double currentVal = values.isNotEmpty ? values.last : 0;
    final double avg = values.isEmpty ? 0 : values.reduce((a, b) => a + b) / values.length;
    final double max = values.isEmpty ? 0 : values.reduce((a, b) => a > b ? a : b);
    final double min = values.isEmpty ? 0 : values.reduce((a, b) => a < b ? a : b);

    final double safeMin = _getSafeMin();
    final double safeMax = _getSafeMax();
    final ChartRange range = computeChartRange(
      values,
      safeMin: safeMin,
      safeMax: safeMax,
      floor: _getAxisFloor(),
    );

    // Time axis: x is minutes before now, from the oldest reading to now.
    final bool canDraw = _chartPoints.length >= 2;
    final Duration span = _spanOf(_chartPoints.map((p) => p.time));
    final double maxX = canDraw ? math.max(0.0, _minutesFromNow(_chartPoints.last.time)) : 0;
    final double minX = canDraw ? math.min(_minutesFromNow(_chartPoints.first.time), maxX - 1) : -1;
    final double labelStep = _labelStepMinutes(maxX - minX);

    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: Colors.transparent,
        elevation: 0,
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_ios_new_rounded, color: AppColors.textPrimary, size: 20),
          onPressed: () => Navigator.pop(context),
        ),
        title: Text(
          widget.title.toUpperCase(),
          style: const TextStyle(
            color: AppColors.textPrimary,
            fontSize: 14,
            fontWeight: FontWeight.w700,
            letterSpacing: 2,
          ),
        ),
        actions: [
          if (widget.demo)
            const Padding(
              padding: EdgeInsets.only(right: 16),
              child: Center(child: DemoBadge()),
            ),
        ],
      ),
      body: SingleChildScrollView(
        padding: const EdgeInsets.symmetric(horizontal: 24),
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            const SizedBox(height: 20),
            GlassCard(
              padding: const EdgeInsets.all(24),
              child: Column(
                children: [
                  Row(
                    children: [
                      Container(
                        padding: const EdgeInsets.all(12),
                        decoration: BoxDecoration(
                          color: widget.accentColor.withValues(alpha: 0.1),
                          borderRadius: BorderRadius.circular(12),
                        ),
                        child: Icon(widget.icon, color: widget.accentColor, size: 24),
                      ),
                      const SizedBox(width: 16),
                      Expanded(
                        child: Column(
                          crossAxisAlignment: CrossAxisAlignment.start,
                          children: [
                            Text(
                              RU.currentReading,
                              style: TextStyle(
                                color: AppColors.textSecondary.withValues(alpha: 0.6),
                                fontSize: 10,
                                fontWeight: FontWeight.w600,
                                letterSpacing: 1,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 20),
                  Row(
                    crossAxisAlignment: CrossAxisAlignment.baseline,
                    textBaseline: TextBaseline.alphabetic,
                    children: [
                      Text(
                        currentVal.toStringAsFixed(1),
                        style: const TextStyle(
                          color: AppColors.textPrimary,
                          fontSize: 48,
                          fontWeight: FontWeight.w800,
                        ),
                      ),
                      const SizedBox(width: 4),
                      Text(
                        widget.unit,
                        style: TextStyle(
                          color: widget.accentColor,
                          fontSize: 24,
                          fontWeight: FontWeight.w600,
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
            const SizedBox(height: 32),
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: [
                Text(
                  // The time the readings really cover; fewer than two
                  // readings in the 24 hours: the panel below says so.
                  canDraw ? S.current.trendFor(span) : RU.trend24h,
                  style: const TextStyle(
                    color: AppColors.textSecondary,
                    fontSize: 10,
                    fontWeight: FontWeight.w600,
                    letterSpacing: 1.5,
                  ),
                ),
                Text(
                  '${RU.safeZone}: $safeMin - $safeMax ${widget.unit}',
                  style: TextStyle(
                    color: AppColors.textTertiary.withValues(alpha: 0.5),
                    fontSize: 10,
                  ),
                ),
              ],
            ),
            const SizedBox(height: 16),
            GlassCard(
              padding: const EdgeInsets.fromLTRB(8, 24, 16, 16),
              child: SizedBox(
                height: 280, // Increased height for better visibility
                child: !canDraw
                    ? _buildNotEnoughData()
                    : LineChart(
                  LineChartData(
                    minX: minX,
                    maxX: maxX,
                    minY: range.minY,
                    maxY: range.maxY,
                    // fl_chart draws outside the chart box unless told to clip.
                    clipData: const FlClipData.all(),
                    lineTouchData: LineTouchData(
                      touchTooltipData: LineTouchTooltipData(
                        getTooltipColor: (touchedSpot) => AppColors.surface.withValues(alpha: 0.95),
                        tooltipRoundedRadius: 12,
                        tooltipPadding: const EdgeInsets.all(12),
                        getTooltipItems: (touchedSpots) {
                          return touchedSpots.map((spot) {
                            return LineTooltipItem(
                              '${spot.y.toStringAsFixed(1)} ${widget.unit}\n',
                              const TextStyle(color: AppColors.textPrimary, fontWeight: FontWeight.bold, fontSize: 13),
                              children: [
                                TextSpan(
                                  text: DateFormat('HH:mm').format(_chartPoints[spot.spotIndex].time.toLocal()),
                                  style: TextStyle(color: widget.accentColor, fontWeight: FontWeight.normal, fontSize: 11),
                                ),
                              ],
                            );
                          }).toList();
                        },
                      ),
                      handleBuiltInTouches: true,
                    ),
                    gridData: FlGridData(
                      show: true,
                      drawVerticalLine: false,
                      horizontalInterval: range.interval,
                      getDrawingHorizontalLine: (value) => FlLine(
                        color: AppColors.textTertiary.withValues(alpha: 0.03),
                        strokeWidth: 1,
                      ),
                    ),
                    titlesData: FlTitlesData(
                      show: true,
                      rightTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      topTitles: const AxisTitles(sideTitles: SideTitles(showTitles: false)),
                      bottomTitles: AxisTitles(
                        sideTitles: SideTitles(
                          showTitles: true,
                          reservedSize: 34,
                          interval: labelStep,
                          getTitlesWidget: (value, meta) {
                            // fl_chart also asks for both ends of the axis:
                            // only round times before now get a label.
                            final steps = value / labelStep;
                            if (value > 1e-6 || (steps - steps.round()).abs() > 1e-6) {
                              return const SizedBox();
                            }
                            final label = S.current.minutesAgo(-value.round());

                            return SideTitleWidget(
                              meta: meta,
                              space: 12,
                              child: Text(
                                label,
                                style: TextStyle(
                                  color: AppColors.textTertiary.withValues(alpha: 0.4),
                                  fontSize: 8,
                                  fontWeight: FontWeight.w800,
                                ),
                              ),
                            );
                          },
                        ),
                      ),
                      leftTitles: AxisTitles(
                        sideTitles: SideTitles(
                          showTitles: true,
                          interval: range.interval,
                          reservedSize: 38,
                          getTitlesWidget: (value, meta) => SideTitleWidget(
                            meta: meta,
                            space: 8,
                            child: Text(
                              value.toInt().toString(),
                              style: TextStyle(color: AppColors.textTertiary.withValues(alpha: 0.4), fontSize: 9, fontWeight: FontWeight.bold),
                            ),
                          ),
                        ),
                      ),
                    ),
                    extraLinesData: ExtraLinesData(
                      horizontalLines: [
                        HorizontalLine(
                          y: safeMin,
                          color: AppColors.mint.withValues(alpha: 0.2),
                          strokeWidth: 1.5,
                          dashArray: [8, 4],
                        ),
                        HorizontalLine(
                          y: safeMax,
                          color: AppColors.mint.withValues(alpha: 0.2),
                          strokeWidth: 1.5,
                          dashArray: [8, 4],
                        ),
                      ],
                    ),
                    borderData: FlBorderData(show: false),
                    lineBarsData: [
                      LineChartBarData(
                        spots: [
                          for (final p in _chartPoints) FlSpot(_minutesFromNow(p.time), p.value),
                        ],
                        isCurved: true,
                        curveSmoothness: 0.35,
                        color: widget.accentColor,
                        barWidth: 4,
                        isStrokeCapRound: true,
                        dotData: FlDotData(
                          show: true,
                          getDotPainter: (spot, percent, barData, index) {
                            if (index == barData.spots.length - 1) {
                              return FlDotCirclePainter(
                                radius: 6,
                                color: widget.accentColor,
                                strokeWidth: 3,
                                strokeColor: Colors.white,
                              );
                            }
                            return FlDotCirclePainter(radius: 0);
                          },
                        ),
                        shadow: Shadow(
                          color: widget.accentColor.withValues(alpha: 0.5),
                          blurRadius: 10,
                          offset: const Offset(0, 5),
                        ),
                        belowBarData: BarAreaData(
                          show: true,
                          gradient: LinearGradient(
                            colors: [
                              widget.accentColor.withValues(alpha: 0.25),
                              widget.accentColor.withValues(alpha: 0.05),
                              widget.accentColor.withValues(alpha: 0.0),
                            ],
                            begin: Alignment.topCenter,
                            end: Alignment.bottomCenter,
                          ),
                        ),
                      ),
                    ],
                  ),
                  duration: const Duration(milliseconds: 1000),
                  curve: Curves.easeInOutCubic,
                ),
              ),
            ),
            const SizedBox(height: 32),
            GestureDetector(
              onTap: _showAiAdviserChat,
              child: GlassCard(
                padding: const EdgeInsets.symmetric(vertical: 20, horizontal: 24),
                child: Row(
                  children: [
                    Shimmer.fromColors(
                      baseColor: widget.accentColor,
                      highlightColor: Colors.white,
                      child: const Icon(Icons.psychology_rounded, size: 24),
                    ),
                    const SizedBox(width: 16),
                    Expanded(
                      child: Column(
                        crossAxisAlignment: CrossAxisAlignment.start,
                        children: [
                          Text(
                            RU.askAi,
                            style: const TextStyle(
                              color: AppColors.textPrimary,
                              fontSize: 13,
                              fontWeight: FontWeight.w800,
                              letterSpacing: 1,
                            ),
                          ),
                          Text(
                            S.current.deepAnalysis,
                            style: const TextStyle(
                              color: AppColors.textSecondary,
                              fontSize: 11,
                            ),
                          ),
                        ],
                      ),
                    ),
                    Icon(Icons.arrow_forward_ios_rounded, color: widget.accentColor, size: 14),
                  ],
                ),
              ),
            ),
            const SizedBox(height: 32),
            Row(
              children: [
                Expanded(child: _buildStatItem(RU.average, avg, Icons.analytics_outlined)),
                const SizedBox(width: 12),
                Expanded(child: _buildStatItem(RU.peak, max, Icons.trending_up_rounded)),
                const SizedBox(width: 12),
                Expanded(child: _buildStatItem(RU.lowest, min, Icons.trending_down_rounded)),
              ],
            ),
            const SizedBox(height: 32),
            Text(
              RU.dynamicInsight,
              style: const TextStyle(
                color: AppColors.textSecondary,
                fontSize: 10,
                fontWeight: FontWeight.w600,
                letterSpacing: 2,
              ),
            ),
            const SizedBox(height: 16),
            GlassCard(
              padding: const EdgeInsets.all(20),
              child: _isLoadingAi 
                ? _buildShimmerLoading()
                : Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Row(
                        children: [
                          Icon(Icons.auto_awesome_rounded, color: widget.accentColor, size: 18),
                          const SizedBox(width: 10),
                          Text(
                            S.current.geminiAnalysis,
                            style: const TextStyle(
                              color: AppColors.textPrimary,
                              fontSize: 15,
                              fontWeight: FontWeight.w700,
                            ),
                          ),
                        ],
                      ),
                      const SizedBox(height: 12),
                      Text(
                        _aiInsight ?? S.current.readyToAnalyze,
                        style: const TextStyle(
                          color: AppColors.textSecondary,
                          fontSize: 13,
                          height: 1.6,
                        ),
                      ),
                    ],
                  ),
            ),
            const SizedBox(height: 48),
          ],
        ),
      ),
    );
  }

  /// In place of the chart when the 24 hours hold fewer than two readings:
  /// one dot is not a trend, and nothing is made up to fill the chart.
  Widget _buildNotEnoughData() {
    return Center(
      child: Column(
        mainAxisSize: MainAxisSize.min,
        children: [
          Icon(Icons.show_chart_rounded, color: AppColors.textTertiary.withValues(alpha: 0.5), size: 40),
          const SizedBox(height: 12),
          Text(
            S.current.notEnoughData,
            style: const TextStyle(color: AppColors.textSecondary, fontSize: 15, fontWeight: FontWeight.w600),
          ),
          const SizedBox(height: 6),
          Text(
            S.current.notEnoughDataHint,
            textAlign: TextAlign.center,
            style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
          ),
        ],
      ),
    );
  }

  Widget _buildShimmerLoading() {
    return Shimmer.fromColors(
      baseColor: AppColors.textTertiary.withValues(alpha: 0.1),
      highlightColor: AppColors.textTertiary.withValues(alpha: 0.2),
      child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Container(width: 150, height: 16, color: Colors.white),
        const SizedBox(height: 12),
        Container(width: double.infinity, height: 12, color: Colors.white),
        const SizedBox(height: 8),
        Container(width: 250, height: 12, color: Colors.white),
      ]),
    );
  }

  Widget _buildStatItem(String label, double val, IconData icon) {
    const Color valueColor = AppColors.textPrimary;
    return GlassCard(
      padding: const EdgeInsets.all(12),
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Icon(icon, color: AppColors.textTertiary.withValues(alpha: 0.4), size: 14),
          const SizedBox(height: 8),
          Text(val.toStringAsFixed(1), style: TextStyle(color: valueColor, fontSize: 18, fontWeight: FontWeight.w800)),
          const SizedBox(height: 2),
          Text(label, style: TextStyle(color: AppColors.textSecondary.withValues(alpha: 0.5), fontSize: 8, fontWeight: FontWeight.w600)),
        ],
      ),
    );
  }

  double _getSafeMin() => widget.metric.safeMin;
  double _getSafeMax() => widget.metric.safeMax;
  // Humidity, moisture and air quality cannot go below zero; temperature has no such limit.
  double? _getAxisFloor() => widget.metric.axisFloor;
}
