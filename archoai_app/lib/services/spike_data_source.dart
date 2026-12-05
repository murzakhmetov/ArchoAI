import '../models/sensor_data.dart';
import 'supabase_service.dart';

/// Where the SPIKE tab gets its readings (public.sensor_data); tests pass a
/// fake one.
abstract class SpikeDataSource {
  Future<SensorData?> latest();

  /// Every real reading of the last [hours], oldest first: empty when there
  /// is none, never filled up with made-up points.
  Future<List<SensorData>> history({int hours = 24});

  /// Newest rows of the realtime channel, newest first.
  Stream<List<Map<String, dynamic>>> stream();
}

/// Reads the Supabase server the app is connected to.
class SupabaseSpikeData implements SpikeDataSource {
  const SupabaseSpikeData();

  @override
  Future<SensorData?> latest() => SupabaseService.instance.getLatestSensorData();

  @override
  Future<List<SensorData>> history({int hours = 24}) =>
      SupabaseService.instance.getSensorDataHistory(hours: hours);

  @override
  Stream<List<Map<String, dynamic>>> stream() => SupabaseService.instance.streamSensorData();
}
