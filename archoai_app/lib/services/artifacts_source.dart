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

/// Where a replaced photo of an artifact is stored; tests pass a fake one.
abstract class ArtifactPhotoStore {
  /// Uploads the file and returns its public URL.
  Future<String> upload(String artifactId, String filePath);

  /// Points the artifact at the new picture.
  Future<void> saveUrl(String artifactId, String url);
}

/// Stores the photo on the Supabase server the app is connected to.
class SupabaseArtifactPhotos implements ArtifactPhotoStore {
  const SupabaseArtifactPhotos();

  @override
  Future<String> upload(String artifactId, String filePath) =>
      SupabaseService.instance.uploadArtifactImage(artifactId, filePath);

  @override
  Future<void> saveUrl(String artifactId, String url) =>
      SupabaseService.instance.updateArtifactImage(artifactId, url);
}
