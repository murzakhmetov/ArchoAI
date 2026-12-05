import '../models/artifact_model.dart';
import 'supabase_service.dart';

/// Where the artifacts screen gets its list; tests pass a fake one.
abstract class ArtifactsSource {
  Future<List<ArtifactModel>> load();

  /// Realtime list of artifacts. It can fail or end (the Supabase stream
  /// closes after one failed re-fetch); the screen then subscribes again.
  Stream<List<ArtifactModel>> stream();
}

/// Reads the Supabase server the app is connected to.
class SupabaseArtifacts implements ArtifactsSource {
  const SupabaseArtifacts();

  @override
  Future<List<ArtifactModel>> load() => SupabaseService.instance.getArtifacts();

  @override
  Stream<List<ArtifactModel>> stream() => SupabaseService.instance.streamArtifacts();
}
