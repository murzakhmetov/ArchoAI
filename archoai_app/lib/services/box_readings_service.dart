import '../models/box_data.dart';
import 'supabase_service.dart';

/// Where the Box tab gets its readings; tests pass a fake one.
abstract class BoxReadingsSource {
  /// Newest readings, oldest first.
  Future<List<BoxReading>> fetchRecent({int limit = 100});
}

/// Reads public.box_data on the Supabase server the app is connected to.
class SupabaseBoxReadings implements BoxReadingsSource {
  const SupabaseBoxReadings();

  @override
  Future<List<BoxReading>> fetchRecent({int limit = 100}) =>
      SupabaseService.instance.getBoxReadings(limit: limit);
}
