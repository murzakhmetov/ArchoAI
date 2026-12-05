import 'dart:async';
import 'dart:io';
import 'package:flutter/foundation.dart';
import 'package:path/path.dart' as p;
import 'package:supabase_flutter/supabase_flutter.dart';
import '../models/box_data.dart';
import '../models/sensor_data.dart';
import '../models/artifact_location.dart';
import '../models/artifact_model.dart';
import 'auth_failover.dart';
import 'backend_service.dart';
import 'local_storage_service.dart';
import 'model_storage.dart';

class SupabaseService {
  static SupabaseService? _instance;
  SupabaseService._() {
    _generation = BackendService.instance.generation;
    BackendService.instance.addListener(_onServerChanged);
  }

  static SupabaseService get instance {
    _instance ??= SupabaseService._();
    return _instance!;
  }

  /// Always the client of the server in use (BackendService reconnects it).
  SupabaseClient get _client => Supabase.instance.client;

  int _generation = 0;

  /// Another server holds other data: the once-per-connection work runs again.
  /// A seeding run of the previous server is left alone: it uses that
  /// server's (now closed) client, and [_seedIfStillEmpty] starts a new one.
  void _onServerChanged() {
    final generation = BackendService.instance.generation;
    if (generation == _generation) return;
    _generation = generation;
    _modelFilesLinked = false;
  }

  //  Auth

  User? get currentUser => _client.auth.currentUser;
  bool get isLoggedIn => currentUser != null;

  Stream<AuthState> get authStateChanges => _client.auth.onAuthStateChange;

  /// Signs in on the server in use. With a second server configured, the
  /// same account is signed in there in the background (BackendService).
  /// When that server gives no answer (the Pi's local address on mobile
  /// data) and Auto is on, signs in on the other server and switches to it.
  /// gotrue has no timeout of its own: without one a server that never
  /// answers would keep the spinner going until the OS gives up (minutes).
  Future<AuthResponse> signIn(String email, String password) async {
    final AuthResponse response;
    try {
      response = await _client.auth
          .signInWithPassword(
            email: email,
            password: password,
          )
          .timeout(AuthFailover.timeout);
    } catch (e) {
      final moved = await _onOtherServer(e, email, password, register: false);
      if (moved == null) rethrow;
      return moved;
    }
    unawaited(BackendService.instance.mirrorAccount(email, password));
    return response;
  }

  Future<AuthResponse> signUp(String email, String password) async {
    final AuthResponse response;
    try {
      response = await _client.auth
          .signUp(
            email: email,
            password: password,
          )
          .timeout(AuthFailover.timeout);
    } catch (e) {
      final moved = await _onOtherServer(e, email, password, register: true);
      if (moved == null) rethrow;
      return moved;
    }
    unawaited(BackendService.instance.mirrorAccount(email, password));
    return response;
  }

  /// Null when [error] is not a missing answer or no other server can be
  /// used; the caller then shows the original error.
  Future<AuthResponse?> _onOtherServer(
    Object error,
    String email,
    String password, {
    required bool register,
  }) async {
    if (!isConnectionError(error)) return null;
    final backend = BackendService.instance;
    final failed = backend.active;
    final target = await backend.failoverTarget();
    if (target == null) return null;
    debugPrint('Auth: ${backend.active?.host} gives no answer, using ${target.host}');
    // A wrong password here is thrown to the screen, before any switch.
    final response = await AuthFailover.signIn(
      target: target,
      email: email,
      password: password,
      register: register,
    );
    final switchError = await backend.useForThisRun(target, from: failed);
    if (switchError != null) throw Exception(switchError);
    return response;
  }

  /// Signs out of the server in use and drops the sessions kept for the other.
  Future<void> signOut() async {
    await BackendService.instance.forgetOtherSessions();
    await _client.auth.signOut();
  }

  //  Sensor Data 

  Future<List<SensorData>> getSensorData({int limit = 50}) async {
    final response = await _client
        .from('sensor_data')
        .select()
        .order('created_at', ascending: false)
        .limit(limit);

    return (response as List)
        .map((json) => SensorData.fromJson(json))
        .toList();
  }

  Future<SensorData?> getLatestSensorData() async {
    final response = await _client
        .from('sensor_data')
        .select()
        .order('created_at', ascending: false)
        .limit(1);

    final list = response as List;
    if (list.isEmpty) return null;
    return SensorData.fromJson(list.first);
  }

  /// Newest Box readings (public.box_data), returned oldest first.
  Future<List<BoxReading>> getBoxReadings({int limit = 100}) async {
    final response = await _client
        .from('box_data')
        .select('id, temperature, humidity, created_at')
        .order('created_at', ascending: false)
        .limit(limit);

    return (response as List)
        .map((json) => BoxReading.fromJson(Map<String, dynamic>.from(json as Map)))
        .whereType<BoxReading>()
        .toList()
        .reversed
        .toList();
  }

  Stream<List<Map<String, dynamic>>> streamSensorData() {
    return _client
        .from('sensor_data')
        .stream(primaryKey: ['id'])
        .order('created_at', ascending: false)
        .limit(20);
  }

  /// Rows per request. PostgREST returns at most this many (max_rows in
  /// supabase/config.toml; the cloud project has the same default).
  static const int _historyPageSize = 1000;

  /// The history window is read as this many time slices at the same time.
  static const int _historySlices = 6;

  /// Every reading of the last [hours], oldest first. Only the real rows: a
  /// sparse or empty window gives a short or empty list, never made-up points.
  ///
  /// The ESP32 posts about every 6 s (some 14 400 rows a day), but PostgREST
  /// returns at most [_historyPageSize] rows per request. So the window is cut
  /// into time slices that are read in parallel, each one page by page.
  Future<List<SensorData>> getSensorDataHistory({int hours = 24}) async {
    final now = DateTime.now().toUtc();
    final since = now.subtract(Duration(hours: hours));
    final step = Duration(hours: hours) ~/ _historySlices;
    final slices = await Future.wait([
      for (var i = 0; i < _historySlices; i++)
        _sensorRowsBetween(
          since.add(step * i),
          // The newest slice is open-ended: rows that arrive meanwhile count too.
          i == _historySlices - 1 ? null : since.add(step * (i + 1)),
        ),
    ]);

    // A row that moved to the next page while paging comes back twice.
    final seen = <int>{};
    final rows = [
      for (final slice in slices)
        for (final row in slice)
          if (row.id == null || seen.add(row.id!)) row,
    ];
    rows.sort((a, b) {
      final byTime = a.createdAt.compareTo(b.createdAt);
      return byTime != 0 ? byTime : (a.id ?? 0).compareTo(b.id ?? 0);
    });
    return rows;
  }

  /// All rows with [from] <= created_at < [to] (no upper bound when [to] is
  /// null), newest first, read page by page.
  Future<List<SensorData>> _sensorRowsBetween(DateTime from, DateTime? to) async {
    final rows = <SensorData>[];
    for (var offset = 0;; offset += _historyPageSize) {
      var query = _client
          .from('sensor_data')
          .select()
          .gte('created_at', from.toUtc().toIso8601String());
      if (to != null) query = query.lt('created_at', to.toUtc().toIso8601String());
      // id orders the rows that share one timestamp, so the pages neither
      // skip nor repeat them.
      final page = await query
          .order('created_at', ascending: false)
          .order('id', ascending: false)
          .range(offset, offset + _historyPageSize - 1);
      rows.addAll(page.map(SensorData.fromJson));
      if (page.length < _historyPageSize) return rows;
    }
  }

  //  Artifacts 

  /// With [seedIfEmpty] an empty collection is filled with the demo artifacts.
  /// Only the artifacts screen should do that: several screens load the list at
  /// startup and each of them would otherwise seed on its own.
  Future<List<ArtifactModel>> getArtifacts({bool seedIfEmpty = true}) async {
    _linkModelFilesOnce();
    final response = await _client
        .from('artifacts')
        .select()
        .order('created_at', ascending: false);
    var list = (response as List).map((json) => ArtifactModel.fromJson(json)).toList();
    
    // Auto-seed if empty. Not with two servers: each empty server would get
    // its own demo rows and the replicator would then copy both sets.
    if (list.isEmpty && isLoggedIn && seedIfEmpty && !BackendService.instance.hasFallback) {
      await _seedIfStillEmpty();
      final seeded = await _client
          .from('artifacts')
          .select()
          .order('created_at', ascending: false);
      list = (seeded as List).map((json) => ArtifactModel.fromJson(json)).toList();
    }

    return _withLocalModelState(list);
  }

  /// Realtime list of artifacts, with the same per-device model state as
  /// [getArtifacts] applied to every emission.
  Stream<List<ArtifactModel>> streamArtifacts() {
    return _client
        .from('artifacts')
        .stream(primaryKey: ['id'])
        .order('created_at', ascending: false)
        .asyncMap((data) => _withLocalModelState(
              data.map((json) => ArtifactModel.fromJson(json)).toList(),
            ));
  }

  Future<void>? _seeding;
  int _seedingGeneration = -1;

  // Concurrent callers share one seeding run, and the table is checked again
  // right before inserting, so the demo rows are never inserted twice. A run
  // belongs to one server: it keeps that server's client from start to end.
  Future<void> _seedIfStillEmpty() {
    final generation = BackendService.instance.generation;
    final running = _seeding;
    if (running != null && _seedingGeneration == generation) return running;
    final client = _client;
    final run = () async {
      final existing = await client.from('artifacts').select('id').limit(1);
      if ((existing as List).isEmpty) await seedArtifacts(client);
    }();
    _seeding = run;
    _seedingGeneration = generation;
    return run.whenComplete(() {
      if (identical(_seeding, run)) _seeding = null;
    });
  }

  /// Sets [ArtifactModel.localModelPath] from what is actually on this device.
  /// A path that came from the database belongs to another device or an old
  /// install, so it is never trusted.
  Future<List<ArtifactModel>> _withLocalModelState(
    List<ArtifactModel> artifacts,
  ) async {
    final taskIds = await LocalStorageService.instance.getTripoTaskIds();
    final result = <ArtifactModel>[];
    for (final artifact in artifacts) {
      if (await LocalStorageService.instance.modelExists(artifact.id)) {
        final localPath =
            await LocalStorageService.instance.getModelSavePath(artifact.id);
        result.add(artifact.copyWith(
          localModelPath: localPath,
          clearTripoTaskId: true,
        ));
      } else {
        // No model on this device: a stored Tripo task can still deliver it.
        result.add(artifact.copyWith(
          clearLocalModelPath: true,
          tripoTaskId: taskIds[artifact.id],
        ));
      }
    }
    return result;
  }

  Future<String> uploadArtifactImage(String artifactId, String filePath) async {
    final file = File(filePath);
    final extension = p.extension(filePath).replaceFirst('.', '').toLowerCase();
    final ext = extension.isEmpty ? 'jpg' : extension;
    final storagePath = 'artifacts/$artifactId.$ext';
    
    await _client.storage
        .from('artifact-images')
        .upload(storagePath, file, fileOptions: const FileOptions(upsert: true));
    
    final publicUrl = _client.storage
        .from('artifact-images')
        .getPublicUrl(storagePath);
    
    return publicUrl;
  }

  /// Stores a model file in the first Supabase model batch that has room (see
  /// supabase/migrations: models-01, models-02, ...). Buckets share the plan's
  /// storage quota, the batches only fill up in order. Returns the permanent
  /// public URL. Throws [ModelStorageException] with a readable message.
  Future<StoredModel> uploadArtifactModel(
    String artifactId,
    String filePath, {
    String? tripoTaskId,
  }) async {
    final file = File(filePath);
    final size = await file.length();
    if (size <= 0) throw ModelStorageException('The model file is empty.');
    if (size > maxModelBytes) {
      throw ModelStorageException('The model is larger than the ${maxModelBytes ~/ (1024 * 1024)} MB upload limit.');
    }

    final objectPath = '$artifactId.glb';
    // One upload talks to one server from start to end: a server switch in
    // the middle closes this client, so the rest fails instead of landing on
    // the other server.
    final client = _client;
    final connection = BackendService.instance.generation;
    if (isDatabaseId(artifactId) && !await _artifactExists(client, artifactId)) {
      throw ModelStorageException(
        'This artifact is not on the server in use yet. The model stays on this device; try again later.',
      );
    }

    Future<void> upload(String bucket) async {
      try {
        await client.storage.from(bucket).upload(
              objectPath,
              file,
              fileOptions: FileOptions(
                // An upsert needs SELECT and UPDATE policies as well. The model batches have them
                // for signed-in users; the legacy bucket only accepts plain inserts.
                upsert: bucket != legacyModelBucket,
                contentType: 'model/gltf-binary',
              ),
            );
      } on StorageException catch (e) {
        throw ModelStorageException.fromStorage(e, bucket);
      }
    }

    // A regenerated model replaces the previous file in the SAME batch while that batch
    // still accepts it, so no orphan is left behind. If it refuses (the total cap is
    // reached or the batch was retired), the file goes to a batch picked now and the old
    // object stays until it is removed by hand.
    var bucket = await _bucketOfPreviousUpload(client, artifactId, objectPath);
    if (bucket != null) {
      try {
        await upload(bucket);
      } on ModelStorageException catch (e) {
        // Only a refusal (cap reached, batch retired) sends the file to another batch. Any other
        // failure is reported as it is, so a flaky connection does not leave stray copies behind.
        if (!e.refused) rethrow;
        bucket = null;
      }
    }
    if (bucket == null) {
      bucket = await _pickModelBucket(client, size);
      await upload(bucket);
    }

    final url = client.storage.from(bucket).getPublicUrl(objectPath);

    // Recording the file is bookkeeping (usage per batch): its failure must not
    // fail an upload that already succeeded.
    String? fileId;
    try {
      final result = await client.rpc('register_model_file', params: {
        'p_bucket_id': bucket,
        'p_object_path': objectPath,
        if (isDatabaseId(artifactId)) 'p_artifact_id': artifactId,
        'p_source': 'tripo',
        'p_tripo_task_id': ?tripoTaskId,
      });
      if (result is String && result.isNotEmpty) fileId = result;
    } catch (e) {
      debugPrint('register_model_file failed for $bucket/$objectPath: $e');
    }

    return StoredModel(
      bucketId: bucket,
      objectPath: objectPath,
      url: url,
      sizeBytes: size,
      fileId: fileId,
      connection: connection,
    );
  }

  /// False only when the server definitely has no such artifact (it was made
  /// on the other server and not copied yet). A failed check lets the upload
  /// go ahead, as before.
  Future<bool> _artifactExists(SupabaseClient client, String artifactId) async {
    try {
      final rows = await client.from('artifacts').select('id').eq('id', artifactId).limit(1);
      return rows.isNotEmpty;
    } catch (e) {
      debugPrint('Could not check artifact $artifactId: $e');
      return true;
    }
  }

  /// Bucket that already holds this artifact's own `<id>.glb`, if any.
  Future<String?> _bucketOfPreviousUpload(
    SupabaseClient client,
    String artifactId,
    String objectPath,
  ) async {
    if (!isDatabaseId(artifactId)) return null;
    try {
      final rows = await client
          .from('model_files')
          .select('bucket_id')
          .eq('artifact_id', artifactId)
          .eq('object_path', objectPath)
          .order('created_at', ascending: false)
          .limit(1);
      if (rows.isEmpty) return null;
      final bucket = rows.first['bucket_id'];
      return bucket is String && bucket != legacyModelBucket ? bucket : null;
    } catch (e) {
      debugPrint('Could not look up the previous upload of $artifactId: $e');
      return null;
    }
  }

  bool _modelFilesLinked = false;

  /// Files that the Python rig stored are recorded as anonymous (anon cannot attach a
  /// file to an artifact). This links them to their artifacts, once per app session.
  /// Best effort: a failure only costs bookkeeping, never a model.
  Future<void> _linkModelFilesOnce() async {
    if (_modelFilesLinked || !isLoggedIn) return;
    _modelFilesLinked = true;
    try {
      await _client.rpc('link_model_files');
    } catch (e) {
      debugPrint('link_model_files failed: $e');
    }
  }

  Future<String> _pickModelBucket(SupabaseClient client, int sizeBytes) async {
    try {
      final result =
          await client.rpc('pick_model_bucket', params: {'p_size_bytes': sizeBytes});
      if (result is String && result.isNotEmpty) return result;
      throw ModelStorageException('Unexpected answer from pick_model_bucket.');
    } on PostgrestException catch (e) {
      // A project without the migrations still works through the legacy bucket.
      if (isMissingBatchFunction(e)) return legacyModelBucket;
      throw ModelStorageException.fromPostgrest(e);
    }
  }

  /// Points the artifact at its stored model. The Tripo task id is cleared: it
  /// is only needed until the model is stored. Throws when nothing was updated
  /// (the row is gone, or RLS refused), because an update that matches no row
  /// does not raise an error on its own.
  Future<void> attachModelToArtifact(String artifactId, StoredModel model) async {
    final connection = model.connection;
    if (connection != null && connection != BackendService.instance.generation) {
      throw StateError('The server was switched during the upload; the model stays on this device.');
    }
    final rows = await _client
        .from('artifacts')
        .update({
          'model_url': model.url,
          'model_file_id': model.fileId,
          'tripo_task_id': null,
        })
        .eq('id', artifactId)
        .select('id');
    if (rows.isEmpty) {
      throw StateError('Artifact $artifactId was not updated (no access or deleted).');
    }
  }

  /// Stores (or clears, with null) the Tripo task of an artifact so a paid
  /// generation can be recovered from any device. Best effort for callers.
  Future<void> updateArtifactTaskId(String artifactId, String? taskId) async {
    await _client
        .from('artifacts')
        .update({'tripo_task_id': taskId})
        .eq('id', artifactId);
  }

  Future<void> updateArtifactImage(String artifactId, String imageUrl) async {
    await _client
        .from('artifacts')
        .update({'image_path': imageUrl})
        .eq('id', artifactId);
  }

  //  Artifact locations (public.artifact_locations, migration 20261203000002)

  /// Every saved location by artifact id. A separate query on purpose: on a
  /// server without the table only this call fails, not the artifact list.
  Future<Map<String, ArtifactLocation>> getArtifactLocations() async {
    final response = await _client
        .from('artifact_locations')
        .select('artifact_id, latitude, longitude, accuracy, updated_at');
    final locations = <String, ArtifactLocation>{};
    for (final row in response as List) {
      final loc = ArtifactLocation.fromJson(Map<String, dynamic>.from(row as Map));
      if (loc != null) locations[loc.artifactId] = loc;
    }
    return locations;
  }

  /// Saves (or replaces) the location of an artifact and returns the stored row.
  Future<ArtifactLocation> setArtifactLocation(ArtifactLocation location) async {
    final row = await _client
        .from('artifact_locations')
        .upsert(location.toUpsertJson(), onConflict: 'artifact_id')
        .select('artifact_id, latitude, longitude, accuracy, updated_at')
        .single();
    return ArtifactLocation.fromJson(row) ?? location;
  }

  Future<ArtifactModel> createArtifact(Map<String, dynamic> data) async {
    final response = await _client
        .from('artifacts')
        .insert(data)
        .select()
        .single();
    
    return ArtifactModel.fromJson(response);
  }

  // Models live in the Supabase batches (see uploadArtifactModel). Only their
  // permanent public URL (model_url) is written to artifacts, never the
  // temporary Tripo link and never the device-specific local file path.

  Future<void> seedArtifacts([SupabaseClient? client]) async {
    final samples = [
      {
        'name': 'Керамический сосуд #17',
        'image_path': '',
        'type': 'Керамика',
        'material': 'Глина обожжённая',
        'era': 'VI век до н.э.',
        'purpose': 'Хранение жидкостей',
        'condition': 'Хорошее',
        'crack_percentage': 2.3,
        'status': 'cataloged',
      },
      {
        'name': 'Бронзовый наконечник копья',
        'image_path': '',
        'type': 'Оружие',
        'material': 'Бронза',
        'era': 'VIII век до н.э.',
        'purpose': 'Боевое применение',
        'condition': 'Удовлетворительное',
        'crack_percentage': 12.7,
        'status': 'cataloged',
      },
      {
        'name': 'Глиняная табличка с клинописью',
        'image_path': '',
        'type': 'Табличка',
        'material': 'Глина необожжённая',
        'era': 'III тыс. до н.э.',
        'purpose': 'Учётная запись',
        'condition': 'Критическое',
        'crack_percentage': 34.5,
        'status': 'restoration',
      },
      {
        'name': 'Золотая фибула',
        'image_path': '',
        'type': 'Украшение',
        'material': 'Золото',
        'era': 'V век н.э.',
        'purpose': 'Застёжка для одежды',
        'condition': 'Отличное',
        'crack_percentage': 0.0,
        'status': 'cataloged',
      },
    ];
    await (client ?? _client).from('artifacts').insert(samples);
  }
}
