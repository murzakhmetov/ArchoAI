import 'dart:io';
import 'dart:async';
import 'dart:math' as math;
import 'package:url_launcher/url_launcher.dart';
import 'package:flutter/material.dart';
import 'package:flutter/services.dart' show PlatformException;
import 'package:image_picker/image_picker.dart';
import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/artifact_location.dart';
import '../../models/artifact_model.dart';
import '../../models/model_progress.dart';
import '../../services/artifacts_source.dart';
import '../../services/supabase_service.dart';
import '../../services/phone_location.dart';
import '../../services/ai_service.dart';
import '../../services/tripo_service.dart';
import '../../services/local_storage_service.dart';
import '../../services/model_storage.dart';
import '../scanner/model_viewer_screen.dart';
import '../../widgets/angle_gallery.dart';
import '../../widgets/artifact_location_row.dart';
import '../../widgets/glass_card.dart';
import '../../services/redact.dart';

/// True when the artifact has a 3D model. A stored Tripo task counts too: its
/// model can still be fetched.
bool artifactHasModel(ArtifactModel artifact) =>
    (artifact.localModelPath != null && artifact.localModelPath!.isNotEmpty) ||
    (artifact.modelUrl != null && artifact.modelUrl!.isNotEmpty) ||
    (artifact.tripoTaskId != null && artifact.tripoTaskId!.isNotEmpty);

/// The live row of an open model viewer; refresh() makes the viewer look at it
/// again (a row can go stale without changing).
class _LiveRow extends ValueNotifier<ArtifactModel> {
  _LiveRow(super.value);

  void refresh() => notifyListeners();
}

class ArtifactsScreen extends StatefulWidget {
  const ArtifactsScreen({super.key, this.locationSource, this.artifactsSource, this.photoStore, this.modelProgress});

  /// Phone GPS; tests pass a fake one.
  final PhoneLocationSource? locationSource;

  /// The artifact list and its realtime stream; tests pass a fake one.
  final ArtifactsSource? artifactsSource;

  /// Where a replaced photo is stored; tests pass a fake one.
  final ArtifactPhotoStore? photoStore;

  /// Which rows wait for the scanner's 3D model; tests pass one with their own clock.
  final ModelProgress? modelProgress;

  @override
  State<ArtifactsScreen> createState() => _ArtifactsScreenState();
}

class _ArtifactsScreenState extends State<ArtifactsScreen> {
  final SupabaseService _supabaseService = SupabaseService.instance;
  final AiService _aiService = AiService();
  final ImagePicker _picker = ImagePicker();
  
  late final PhoneLocationSource _locator = widget.locationSource ?? const GeolocatorLocationSource();
  late final ArtifactsSource _source = widget.artifactsSource ?? const SupabaseArtifacts();
  late final ArtifactPhotoStore _photos = widget.photoStore ?? const SupabaseArtifactPhotos();

  /// Saved locations by artifact id (public.artifact_locations).
  Map<String, ArtifactLocation> _locations = const {};

  /// Artifact whose location is being taken or saved.
  String? _locatingId;

  Future<void> _openMap(ArtifactLocation location) async {
    if (!await launchUrl(location.mapsUri, mode: LaunchMode.externalApplication)) {
      if (mounted) {
        ScaffoldMessenger.of(context).showSnackBar(
          SnackBar(content: Text(S.current.mapsOpenFailed)),
        );
      }
    }
  }

  List<ArtifactModel> _artifacts = [];
  bool _isLoading = true;
  // Why the list could not be loaded (null when it could). An empty list with
  // this set is not "no artifacts": the server was not reached.
  String? _loadError;
  bool _isAiAnalyzing = false;
  int _aiProgress = 0;
  String _aiStatus = '';
  String? _uploadingArtifactId;
  StreamSubscription? _artifactsSubscription;
  Timer? _resubscribeTimer;
  int _streamFailures = 0;

  /// Which rows wait for the scanner's 3D model (status 'processing').
  late final ModelProgress _progress = widget.modelProgress ?? ModelProgress();

  /// While such a row waits, the card is checked again every minute, so a row
  /// the scanner abandoned stops saying "in progress" after 20 minutes.
  Timer? _staleTimer;

  /// The open model viewers' live rows, by artifact id.
  final Map<String, _LiveRow> _liveRows = {};

  /// Every new list: remember the waiting rows and hand the live rows to the
  /// viewers that are open.
  void _listChanged() {
    _progress.observe(_artifacts);
    for (final artifact in _artifacts) {
      _liveRows[artifact.id]?.value = artifact;
    }
    if (_progress.isWatching) {
      _staleTimer ??= Timer.periodic(const Duration(minutes: 1), (_) {
        if (!mounted) return;
        setState(() {});
        // Open viewers look at the row again, so a stale one leaves its spinner.
        for (final live in _liveRows.values) {
          live.refresh();
        }
        if (!_progress.isWatching) {
          _staleTimer?.cancel();
          _staleTimer = null;
        }
      });
    } else {
      _staleTimer?.cancel();
      _staleTimer = null;
    }
  }

  void _openViewer(ArtifactModel artifact) {
    final live = _LiveRow(artifact);
    _liveRows[artifact.id] = live;
    Navigator.of(context)
        .push(MaterialPageRoute(
          builder: (_) => ModelViewerScreen(
            artifact: artifact,
            liveArtifact: live,
            isModelBeingMade: _progress.isMaking,
          ),
        ))
        // Not disposed: the closing route may still hold its listener.
        .whenComplete(() {
      if (_liveRows[artifact.id] == live) _liveRows.remove(artifact.id);
    });
  }

  @override
  void initState() {
    super.initState();
    _loadArtifacts();
    _setupRealtime();
  }

  /// Locations are optional: on a server without the table the list still works.
  Future<void> _loadLocations() async {
    try {
      final locations = await _supabaseService.getArtifactLocations();
      if (!mounted) return;
      setState(() => _locations = Map.unmodifiable(mergeLocations(_locations, locations)));
    } catch (e) {
      debugPrint('Artifact locations not loaded: $e');
    }
  }

  void _putLocation(ArtifactLocation location) {
    setState(() => _locations = Map.unmodifiable({..._locations, location.artifactId: location}));
  }

  /// The button on an artifact card: takes the phone's position and saves it.
  Future<void> _setLocationFromPhone(ArtifactModel artifact) async {
    if (_locatingId != null) return;
    setState(() => _locatingId = artifact.id);
    try {
      final fix = await _locator.current();
      final saved = await _supabaseService.setArtifactLocation(ArtifactLocation(
        artifactId: artifact.id,
        latitude: fix.latitude,
        longitude: fix.longitude,
        accuracy: fix.accuracy,
      ));
      if (!mounted) return;
      _putLocation(saved);
      _showSnack(S.current.locationSaved, background: AppColors.mint);
    } on LocationUnavailable catch (e) {
      if (mounted) _showSnack(e.message, background: AppColors.red);
    } catch (e) {
      if (mounted) _showSnack('${S.current.locationSaveError}: $e', background: AppColors.red);
    } finally {
      if (mounted) setState(() => _locatingId = null);
    }
  }

  /// Saves the position taken while a new artifact was being analysed. Silent:
  /// a missing location never fails the new artifact.
  Future<void> _saveLocationWhenReady(String artifactId, Future<PhoneFix?> fixFuture) async {
    final fix = await fixFuture;
    if (fix == null) return;
    try {
      final saved = await _supabaseService.setArtifactLocation(ArtifactLocation(
        artifactId: artifactId,
        latitude: fix.latitude,
        longitude: fix.longitude,
        accuracy: fix.accuracy,
      ));
      if (mounted) _putLocation(saved);
    } catch (e) {
      debugPrint('Location of the new artifact not saved: $e');
    }
  }

  void _setupRealtime() {
    _resubscribeTimer?.cancel();
    _resubscribeTimer = null;
    // Never two channels at once.
    _artifactsSubscription?.cancel();
    _artifactsSubscription = _source.stream().listen(
      (updatedList) {
        if (!mounted) return;
        _streamFailures = 0;
        setState(() {
          _artifacts = updatedList;
          _isLoading = false;
          _loadError = null;
          _listChanged();
        });
      },
      // A realtime hiccup must not become an unhandled async error.
      onError: (Object e) {
        debugPrint('Artifacts stream error: $e');
        _scheduleResubscribe();
      },
      onDone: _scheduleResubscribe,
    );
  }

  /// The Supabase stream closes for good after one failed re-fetch, and the
  /// list would stop updating. Subscribe again after 5 s, 10 s, 20 s, 40 s,
  /// then every minute while it keeps failing.
  void _scheduleResubscribe() {
    if (!mounted || _resubscribeTimer != null) return;
    _streamFailures++;
    final pause = Duration(seconds: math.min(60, 5 << math.min(_streamFailures - 1, 4)));
    _resubscribeTimer = Timer(pause, () {
      _resubscribeTimer = null;
      if (mounted) _setupRealtime();
    });
  }

  @override
  void dispose() {
    _resubscribeTimer?.cancel();
    _staleTimer?.cancel();
    _artifactsSubscription?.cancel();
    super.dispose();
  }

  Future<void> _loadArtifacts() async {
    setState(() => _isLoading = true);
    try {
      final data = await _source.load();
      if (!mounted) return;
      setState(() {
        _artifacts = data;
        _isLoading = false;
        _loadError = null;
        _listChanged();
      });
      // The server answers again: a realtime stream waiting for its retry
      // does not have to wait any longer.
      if (_resubscribeTimer != null) _setupRealtime();
      unawaited(_loadLocations());
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _isLoading = false;
        // A list already on screen stays; only an empty one needs the message.
        _loadError = _artifacts.isEmpty ? redactSecrets(e) : null;
      });
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(content: Text(S.current.loadErrorSnack(redactSecrets(e)))),
      );
    }
  }

  /// Takes or picks one photo. After the camera or photo permission was denied
  /// the picker throws a PlatformException: say so instead of doing nothing.
  Future<XFile?> _pickPhoto(ImageSource source, double maxSide, int quality) async {
    try {
      return await _picker.pickImage(
        source: source,
        maxWidth: maxSide,
        maxHeight: maxSide,
        imageQuality: quality,
      );
    } on PlatformException catch (e) {
      _showSnack(S.current.cameraAccessDenied(e.message ?? e.code), background: AppColors.red);
      return null;
    }
  }

  /// Camera/gallery chooser shared by every flow on this screen.
  Future<ImageSource?> _pickImageSource(String title, {String? subtitle}) {
    return showModalBottomSheet<ImageSource>(
      context: context,
      backgroundColor: AppColors.surface,
      shape: const RoundedRectangleBorder(
        borderRadius: BorderRadius.vertical(top: Radius.circular(20)),
      ),
      builder: (ctx) => SafeArea(
        child: Padding(
          padding: const EdgeInsets.symmetric(vertical: 16),
          child: Column(
            mainAxisSize: MainAxisSize.min,
            children: [
              Container(
                width: 40,
                height: 4,
                decoration: BoxDecoration(
                  color: AppColors.textTertiary,
                  borderRadius: BorderRadius.circular(2),
                ),
              ),
              const SizedBox(height: 20),
              Text(
                title,
                style: const TextStyle(
                  color: AppColors.textPrimary,
                  fontSize: 18,
                  fontWeight: FontWeight.w700,
                ),
              ),
              if (subtitle != null) ...[
                const SizedBox(height: 4),
                Text(
                  subtitle,
                  style: const TextStyle(
                    color: AppColors.textSecondary,
                    fontSize: 13,
                  ),
                ),
              ],
              const SizedBox(height: 20),
              ListTile(
                leading: Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: AppColors.mint.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(Icons.camera_alt_rounded, color: AppColors.mint),
                ),
                title: Text(S.current.translate('Camera')),
                onTap: () => Navigator.pop(ctx, ImageSource.camera),
              ),
              ListTile(
                leading: Container(
                  padding: const EdgeInsets.all(10),
                  decoration: BoxDecoration(
                    color: AppColors.cyan.withValues(alpha: 0.1),
                    borderRadius: BorderRadius.circular(12),
                  ),
                  child: const Icon(Icons.photo_library_rounded, color: AppColors.cyan),
                ),
                title: Text(S.current.translate('Gallery')),
                onTap: () => Navigator.pop(ctx, ImageSource.gallery),
              ),
            ],
          ),
        ),
      ),
    );
  }

  /// Keeps the Tripo task of [artifactId] on this device (and in the list).
  /// A started task is already paid for: with its id the model can still be
  /// fetched later if polling or the download fails or the app is closed.
  Future<void> _rememberTask(String artifactId, String taskId) async {
    try {
      await LocalStorageService.instance.saveTripoTaskId(artifactId, taskId);
    } catch (e) {
      debugPrint('Could not remember Tripo task $taskId: $e');
    }
    if (!mounted) return;
    setState(() {
      final idx = _artifacts.indexWhere((a) => a.id == artifactId);
      if (idx != -1) {
        _artifacts[idx] = _artifacts[idx].copyWith(tripoTaskId: taskId);
      }
    });
  }

  /// Mirrors the Tripo task id to Supabase (null clears it), so another
  /// device can recover a paid model too. Best effort.
  Future<void> _syncTaskId(String artifactId, String? taskId) async {
    try {
      await _supabaseService.updateArtifactTaskId(artifactId, taskId);
    } catch (e) {
      debugPrint('Could not sync the Tripo task id of $artifactId: $e');
    }
  }

  /// Drops the stored task once its model is saved or the task is dead.
  /// [clearRemote] false keeps the id in Supabase until the cloud copy exists.
  Future<void> _forgetTask(String artifactId, {bool clearRemote = true}) async {
    try {
      await LocalStorageService.instance.clearTripoTaskId(artifactId);
    } catch (e) {
      debugPrint('Could not clear the Tripo task of $artifactId: $e');
    }
    if (clearRemote) await _syncTaskId(artifactId, null);
    if (!mounted) return;
    setState(() {
      final idx = _artifacts.indexWhere((a) => a.id == artifactId);
      if (idx != -1) {
        _artifacts[idx] = _artifacts[idx].copyWith(clearTripoTaskId: true);
      }
    });
  }

  /// Copies the saved model into the Supabase batches so other devices can
  /// open it. Never fails the flow: the model is already safe on this device.
  Future<void> _publishModel(
    ArtifactModel artifact,
    String localPath,
    String taskId,
  ) async {
    if (!isDatabaseId(artifact.id)) return;
    try {
      if (mounted) {
        setState(() {
          _aiStatus = S.current.modelUploadingCloud;
          _aiProgress = 98;
        });
      }
      final stored = await _supabaseService.uploadArtifactModel(
        artifact.id,
        localPath,
        tripoTaskId: taskId,
      );
      await _supabaseService.attachModelToArtifact(artifact.id, stored);
      if (!mounted) return;
      setState(() {
        final idx = _artifacts.indexWhere((a) => a.id == artifact.id);
        if (idx != -1) {
          _artifacts[idx] = _artifacts[idx].copyWith(modelUrl: stored.url);
        }
      });
    } on ModelStorageException catch (e) {
      _showSnack(S.current.modelSavedLocalOnly(e.message));
    } catch (e) {
      debugPrint('Cloud upload of the model failed: $e');
      _showSnack(S.current.modelCloudUploadFailed('$e'));
    }
  }

  void _showSnack(String message, {Color? background}) {
    if (!mounted) return;
    ScaffoldMessenger.of(context).showSnackBar(
      // Error texts can name a request URL with a key or a signed link.
      SnackBar(content: Text(redactSecrets(message)), backgroundColor: background),
    );
  }

  /// Generates a 3D model from [imageFile] and keeps the GLB on this device.
  ///
  /// Returns true on success. A failure is reported with a snackbar and does
  /// not abort the surrounding flow, because the artifact record already exists.
  Future<bool> _generateAndSave3D(ArtifactModel artifact, File imageFile) async {
    try {
      if (mounted) {
        setState(() {
          _aiStatus = S.current.scan3dStarting;
          _aiProgress = 10;
        });
      }

      final taskId = await TripoService.instance.createImageToModelTask(imageFile);
      // Paid for from here on: remember the task before waiting for it.
      await _rememberTask(artifact.id, taskId);
      await _syncTaskId(artifact.id, taskId);

      final result = await TripoService.instance.waitForTask(
        taskId,
        isCancelled: () => !mounted,
        onProgress: (p) {
          if (!mounted) return;
          setState(() {
            _aiProgress = 10 + (p * 0.8).toInt();
            // The overlay adds the percentage itself.
            _aiStatus = S.current.meshGenerating;
          });
        },
      );

      final modelUrl = result.modelUrl;
      if (modelUrl == null) {
        throw TripoException('Tripo finished the task but returned no model.');
      }

      if (mounted) {
        setState(() {
          _aiStatus = S.current.modelDownloading;
          _aiProgress = 95;
        });
      }

      // Tripo links are temporary: keep the GLB on the device right away. The
      // link itself is not written to Supabase, where it would soon be dead.
      final localPath =
          await LocalStorageService.instance.getModelSavePath(artifact.id);
      try {
        await TripoService.instance
            .downloadTaskModel(taskId, localPath, knownUrl: modelUrl);
      } catch (e) {
        // The model exists and was paid for. The task id stays stored, so the
        // artifact keeps its 3D button and "Save to device" can try again.
        debugPrint('Could not save the generated model: $e');
        _showSnack(S.current.modelNotSaved('$e'));
        return false;
      }

      // The model is on this device now. The id stays in Supabase until the
      // cloud copy below exists, so other devices could still recover it.
      await _forgetTask(artifact.id, clearRemote: false);
      if (mounted) {
        setState(() {
          final idx = _artifacts.indexWhere((a) => a.id == artifact.id);
          if (idx != -1) {
            _artifacts[idx] = _artifacts[idx].copyWith(localModelPath: localPath);
          }
        });
      }
      await _publishModel(artifact, localPath, taskId);
      return true;
    } on TripoCancelledException {
      return false;
    } catch (e) {
      debugPrint('3D Generation Error: $e');
      // A task that ended in a terminal failure can never deliver a model.
      if (e is TripoException && e.taskFailed) await _forgetTask(artifact.id);
      // We don't fail the whole artifact creation if 3D fails, just show a minor error
      _showSnack(S.current.scan3dFailed('$e'));
      return false;
    }
  }

  Future<void> _generate3DForExisting(ArtifactModel artifact) async {
    // Show picker to get a new photo for 3D generation
    final ImageSource? source = await _pickImageSource(
      S.current.photoFor3d,
      subtitle: artifact.name,
    );
    if (source == null) return;

    final XFile? image = await _pickPhoto(source, 1024, 80);
    if (image == null || !mounted) return;

    setState(() {
      _isAiAnalyzing = true;
      _aiProgress = 5;
      _aiStatus = S.current.scan3dStarting;
    });

    var created = false;
    try {
      created = await _generateAndSave3D(artifact, File(image.path));
    } finally {
      if (mounted) setState(() => _isAiAnalyzing = false);
    }

    // _generateAndSave3D already reported a failure, so only confirm success.
    if (created) {
      _showSnack(S.current.model3dCreated, background: AppColors.mint);
    }
  }

  Future<void> _analyzeAndCreateArtifact() async {
    final ImageSource? source = await _pickImageSource(S.current.addArtifact);
    if (source == null) return;

    final XFile? image = await _pickPhoto(source, 1024, 80);
    if (image == null || !mounted) return;

    // Taken in parallel with the analysis; null when the phone cannot tell.
    final fixFuture = tryLocate(_locator);

    setState(() {
      _isAiAnalyzing = true;
      _aiProgress = 0;
      _aiStatus = S.current.analyzing;
    });

    try {
      // 1. Analyze with Gemini
      final bytes = await image.readAsBytes();
      final aiData = await _aiService.analyzeArtifact(
        bytes,
        mimeType: _mimeTypeFor(image.path),
      );

      // 2. Upload photo to get URL
      final tempId = DateTime.now().millisecondsSinceEpoch.toString();
      final url = await _supabaseService.uploadArtifactImage(tempId, image.path);

      // 3. Save to DB
      final newArtifactData = {
        ...aiData,
        'image_path': url,
        'created_at': DateTime.now().toUtc().toIso8601String(),
        'status': 'cataloged',
      };

      final newArtifact = await _supabaseService.createArtifact(newArtifactData);
      unawaited(_saveLocationWhenReady(newArtifact.id, fixFuture));
      if (!mounted) return;

      setState(() {
        // The realtime stream may already have delivered the new row.
        if (!_artifacts.any((a) => a.id == newArtifact.id)) {
          _artifacts.insert(0, newArtifact);
        }
      });

      // 4. Start 3D generation (will update state when done)
      final has3D = await _generateAndSave3D(newArtifact, File(image.path));
      if (!mounted) return;

      setState(() => _isAiAnalyzing = false);

      // A failed 3D step already showed its own message.
      if (has3D) {
        _showSnack(S.current.photoSuccess, background: AppColors.mint);
      }
    } catch (e) {
      if (!mounted) return;
      setState(() => _isAiAnalyzing = false);
      _showSnack('${S.current.analysisError}: $e', background: AppColors.red);
    }
  }

  String _mimeTypeFor(String path) =>
      path.toLowerCase().endsWith('.png') ? 'image/png' : 'image/jpeg';

  /// Asks whether the 3D model should be made again from the new photo. Only
  /// "Replace the model" answers yes; Cancel, a tap outside or Back mean no.
  Future<bool> _confirmReplaceModel() async {
    final answer = await showDialog<bool>(
      context: context,
      builder: (ctx) => AlertDialog(
        backgroundColor: AppColors.surface,
        title: Text(S.current.replaceModelTitle),
        content: Text(S.current.replaceModelBody),
        actions: [
          TextButton(
            key: const Key('keep-model'),
            onPressed: () => Navigator.pop(ctx, false),
            child: Text(S.current.replaceModelNo),
          ),
          TextButton(
            key: const Key('replace-model'),
            onPressed: () => Navigator.pop(ctx, true),
            child: Text(S.current.replaceModelYes),
          ),
        ],
      ),
    );
    return answer ?? false;
  }

  Future<void> _pickAndUploadImage(ArtifactModel artifact) async {
    final source = await _pickImageSource(
      artifact.imagePath.isEmpty ? S.current.addPhoto : S.current.changePhoto,
    );
    if (source == null) return;

    final XFile? image = await _pickPhoto(source, 1920, 85);
    if (image == null || !mounted) return;

    // A new model costs a Tripo credit and replaces the one the artifact has
    // (a better one, when it came from the scanner's several views): ask first.
    // No model yet: it is made as before. Declining or dismissing the dialog
    // keeps the model and replaces the photo only.
    // A row the scanner is still making a model for keeps its photo change
    // only: no dialog and no second Tripo job.
    final making = _progress.isMaking(artifact);
    final hadModel = artifactHasModel(artifact);
    final replaceModel = making ? false : (hadModel ? await _confirmReplaceModel() : true);
    if (!mounted) return;

    setState(() {
      _uploadingArtifactId = artifact.id;
      _isAiAnalyzing = replaceModel; // Use global loading for the 3D part too
      _aiStatus = S.current.scan3dStarting;
      _aiProgress = 0;
    });

    try {
      // The storage path is reused for a replaced photo, so add a version
      // query to stop Image.network from showing the cached old picture.
      final storedUrl =
          await _photos.upload(artifact.id, image.path);
      final url = '$storedUrl?v=${DateTime.now().millisecondsSinceEpoch}';
      await _photos.saveUrl(artifact.id, url);
      if (!mounted) return;

      setState(() {
        final idx = _artifacts.indexWhere((a) => a.id == artifact.id);
        if (idx != -1) {
          _artifacts[idx] = _artifacts[idx].copyWith(imagePath: url);
        }
        _uploadingArtifactId = null;
      });

      // Start 3D scan update
      final modelMade = replaceModel && await _generateAndSave3D(artifact, File(image.path));
      if (!mounted) return;

      setState(() => _isAiAnalyzing = false);
      // Say what happened to the model that was already there.
      _showSnack(!hadModel
          ? S.current.photoSuccess
          : !replaceModel
              ? S.current.photoReplacedModelKept
              : modelMade
                  ? S.current.photoAndModelReplaced
                  : S.current.photoReplacedModelNotUpdated);
    } catch (e) {
      if (!mounted) return;
      setState(() {
        _uploadingArtifactId = null;
        _isAiAnalyzing = false;
      });
      _showSnack('${S.current.photoError}: $e');
    }
  }

  @override
  Widget build(BuildContext context) {
    return Stack(
      children: [
        Scaffold(
          backgroundColor: AppColors.background,
          body: RefreshIndicator(
            onRefresh: _loadArtifacts,
            color: AppColors.mint,
            backgroundColor: AppColors.surface,
            child: CustomScrollView(
              slivers: [
                SliverAppBar(
                  expandedHeight: 160,
                  floating: false,
                  pinned: true,
                  backgroundColor: AppColors.background,
                  elevation: 0,
                  flexibleSpace: FlexibleSpaceBar(
                    background: Container(
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          colors: [
                            AppColors.mint.withValues(alpha: 0.1),
                            AppColors.background,
                          ],
                          begin: Alignment.topCenter,
                          end: Alignment.bottomCenter,
                        ),
                      ),
                    ),
                    title: Text(
                      RU.artifacts.toUpperCase(),
                      style: const TextStyle(
                        color: AppColors.textPrimary,
                        fontSize: 16,
                        fontWeight: FontWeight.w900,
                        letterSpacing: 4,
                      ),
                    ),
                    centerTitle: true,
                    titlePadding: const EdgeInsets.only(bottom: 24),
                  ),
                ),
                if (_isLoading)
                  const SliverFillRemaining(
                    child: Center(child: CircularProgressIndicator(color: AppColors.mint)),
                  )
                else if (_artifacts.isEmpty && _loadError != null)
                  // The server was not reached: not the same as an empty collection.
                  SliverFillRemaining(
                    hasScrollBody: false,
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 32),
                        child: Column(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            const Icon(Icons.cloud_off_rounded, color: AppColors.textTertiary, size: 48),
                            const SizedBox(height: 16),
                            Text(
                              S.current.artifactsLoadFailed,
                              key: const Key('artifacts-load-failed'),
                              textAlign: TextAlign.center,
                              style: const TextStyle(color: AppColors.textSecondary, fontSize: 16),
                            ),
                            const SizedBox(height: 8),
                            Text(
                              _loadError!,
                              textAlign: TextAlign.center,
                              style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
                            ),
                            const SizedBox(height: 16),
                            TextButton.icon(
                              onPressed: _loadArtifacts,
                              icon: const Icon(Icons.refresh_rounded),
                              label: Text(S.current.retry),
                              style: TextButton.styleFrom(foregroundColor: AppColors.mint),
                            ),
                          ],
                        ),
                      ),
                    ),
                  )
                else if (_artifacts.isEmpty)
                  // Real data only: an empty server shows an empty list, never invented artifacts.
                  SliverFillRemaining(
                    child: Center(
                      child: Padding(
                        padding: const EdgeInsets.symmetric(horizontal: 32),
                        child: Text(
                          S.current.artifactsEmpty,
                          textAlign: TextAlign.center,
                          style: const TextStyle(color: AppColors.textSecondary),
                        ),
                      ),
                    ),
                  )
                else
                  SliverPadding(
                    padding: const EdgeInsets.symmetric(horizontal: 16, vertical: 8),
                    sliver: SliverList(
                      delegate: SliverChildBuilderDelegate(
                        (context, index) => _buildArtifactCard(_artifacts[index]),
                        childCount: _artifacts.length,
                      ),
                    ),
                  ),
              ],
            ),
          ),
          floatingActionButton: FloatingActionButton(
            onPressed: _isAiAnalyzing ? null : _analyzeAndCreateArtifact,
            backgroundColor: AppColors.mint,
            elevation: 8,
            shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(16)),
            child: const Icon(Icons.add_a_photo_rounded, color: Colors.white),
          ),
        ),
        
        // AI Analyzing Overlay
        if (_isAiAnalyzing)
          Container(
            color: Colors.black.withValues(alpha: 0.8),
            child: Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Container(
                    width: 80,
                    height: 80,
                    padding: const EdgeInsets.all(4),
                    child: CircularProgressIndicator(
                      color: AppColors.mint, 
                      strokeWidth: 4,
                      value: _aiProgress > 0 ? _aiProgress / 100 : null,
                    ),
                  ),
                  const SizedBox(height: 24),
                  Text(
                    _aiProgress > 0 ? '$_aiStatus ($_aiProgress%)' : _aiStatus,
                    textAlign: TextAlign.center,
                    style: const TextStyle(
                      color: Colors.white,
                      fontSize: 14,
                      fontWeight: FontWeight.w600,
                      letterSpacing: 0.5,
                      decoration: TextDecoration.none,
                    ),
                  ),
                  if (_aiProgress > 0) ...[
                    const SizedBox(height: 12),
                    Container(
                      width: 200,
                      height: 2,
                      decoration: BoxDecoration(
                        color: Colors.white.withValues(alpha: 0.1),
                        borderRadius: BorderRadius.circular(1),
                      ),
                      child: FractionallySizedBox(
                        alignment: Alignment.centerLeft,
                        widthFactor: _aiProgress / 100,
                        child: Container(
                          decoration: BoxDecoration(
                            color: AppColors.mint,
                            borderRadius: BorderRadius.circular(1),
                          ),
                        ),
                      ),
                    ),
                  ],
                ],
              ),
            ),
          ),
      ],
    );
  }

  Widget _buildArtifactCard(ArtifactModel artifact) {
    final isUploading = _uploadingArtifactId == artifact.id;
    final hasImage = artifact.imagePath.isNotEmpty;
    final making = _progress.isMaking(artifact);
    // A row the scanner is still working on never offers CREATE 3D.
    final hasModel = making || artifactHasModel(artifact);

    return Container(
      margin: const EdgeInsets.only(bottom: 20),
      child: GlassCard(
        padding: EdgeInsets.zero,
        borderRadius: 20,
        child: Column(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            GestureDetector(
              onTap: isUploading ? null : () => _pickAndUploadImage(artifact),
              child: Stack(
                children: [
                  if (hasImage)
                    Image.network(
                      artifact.imagePath,
                      height: 220,
                      width: double.infinity,
                      fit: BoxFit.cover,
                      errorBuilder: (context, error, stackTrace) =>
                          _buildImagePlaceholder(hasImage: false, isUploading: isUploading),
                    )
                  else
                    _buildImagePlaceholder(hasImage: false, isUploading: isUploading),

                  Positioned.fill(
                    child: DecoratedBox(
                      decoration: BoxDecoration(
                        gradient: LinearGradient(
                          colors: [Colors.black.withValues(alpha: 0.5), Colors.transparent],
                          begin: Alignment.bottomCenter,
                          end: Alignment.center,
                        ),
                      ),
                    ),
                  ),

                  if (isUploading)
                    Positioned.fill(
                      child: Container(
                        color: AppColors.background.withValues(alpha: 0.7),
                        child: Center(
                          child: Column(
                            mainAxisSize: MainAxisSize.min,
                            children: [
                              const CircularProgressIndicator(color: AppColors.mint),
                              const SizedBox(height: 12),
                              Text(
                                S.current.photoUploading,
                                style: const TextStyle(
                                  color: AppColors.textPrimary,
                                  fontSize: 13,
                                  fontWeight: FontWeight.w600,
                                ),
                              ),
                            ],
                          ),
                        ),
                      ),
                    ),

                  if (!isUploading)
                    Positioned(
                      bottom: 12,
                      right: 12,
                      child: Container(
                        padding: const EdgeInsets.symmetric(horizontal: 12, vertical: 6),
                        decoration: BoxDecoration(
                          color: AppColors.surface.withValues(alpha: 0.85),
                          borderRadius: BorderRadius.circular(20),
                          border: Border.all(color: AppColors.mint.withValues(alpha: 0.3)),
                        ),
                        child: Row(
                          mainAxisSize: MainAxisSize.min,
                          children: [
                            Icon(
                              hasImage ? Icons.edit_rounded : Icons.add_a_photo_rounded,
                              color: AppColors.mint,
                              size: 14,
                            ),
                            const SizedBox(width: 6),
                            Text(
                              hasImage ? S.current.changePhoto : S.current.addPhoto,
                              style: const TextStyle(
                                color: AppColors.mint,
                                fontSize: 11,
                                fontWeight: FontWeight.w600,
                              ),
                            ),
                          ],
                        ),
                      ),
                    ),
                ],
              ),
            ),
            
            // Turntable scans: all angle photos (0, 60, ..., 300 degrees).
            AngleStrip(urls: artifact.photoUrls),

            Padding(
              padding: const EdgeInsets.all(20),
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Row(
                    mainAxisAlignment: MainAxisAlignment.spaceBetween,
                    children: [
                      Expanded(
                        child: Text(
                          artifact.name,
                          style: const TextStyle(
                            color: AppColors.textPrimary,
                            fontSize: 22,
                            fontWeight: FontWeight.w900,
                            letterSpacing: -0.5,
                          ),
                        ),
                      ),
                      Container(
                        padding: const EdgeInsets.symmetric(horizontal: 10, vertical: 4),
                        decoration: BoxDecoration(
                          color: AppColors.mint.withValues(alpha: 0.1),
                          borderRadius: BorderRadius.circular(8),
                          border: Border.all(color: AppColors.mint.withValues(alpha: 0.2)),
                        ),
                        child: Text(
                          '${artifact.crackPercentage.toStringAsFixed(1)}%',
                          style: const TextStyle(
                            color: AppColors.mint,
                            fontSize: 12,
                            fontWeight: FontWeight.bold,
                          ),
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 20),
                  
                  _buildInfoTable(artifact),
                  
                  const SizedBox(height: 20),
                  const Divider(color: AppColors.cardBorder, thickness: 1),
                  const SizedBox(height: 12),
                  
                  // Location line
                  ArtifactLocationRow(
                    location: _locations[artifact.id],
                    busy: _locatingId == artifact.id,
                    onOpenMap: _openMap,
                    onSetFromPhone: () => _setLocationFromPhone(artifact),
                  ),
                  const SizedBox(height: 12),

                  // Purpose line
                  Row(
                    children: [
                      Icon(Icons.history_edu_rounded, color: AppColors.textTertiary.withValues(alpha: 0.5), size: 16),
                      const SizedBox(width: 8),
                      Text(
                        '${S.current.purpose}: ',
                        style: const TextStyle(color: AppColors.textTertiary, fontSize: 12),
                      ),
                      Flexible(
                        child: Text(
                          S.current.translate(artifact.purpose),
                          style: const TextStyle(color: AppColors.textSecondary, fontSize: 12, fontWeight: FontWeight.w600),
                          overflow: TextOverflow.ellipsis,
                        ),
                      ),
                    ],
                  ),
                  const SizedBox(height: 16),

                  // === Two Action Buttons ===
                  Row(
                    children: [
                      // ФОТО button
                      Expanded(
                        child: _buildActionButton(
                          icon: hasImage ? Icons.photo_camera_rounded : Icons.add_a_photo_rounded,
                          label: hasImage ? S.current.photoButton : S.current.addPhotoButton,
                          color: hasImage ? AppColors.mint : AppColors.textSecondary,
                          filled: hasImage,
                          onTap: isUploading ? null : () => _pickAndUploadImage(artifact),
                        ),
                      ),
                      const SizedBox(width: 12),
                      // 3D МОДЕЛЬ button
                      Expanded(
                        child: _buildActionButton(
                          icon: Icons.view_in_ar_rounded,
                          busy: making,
                          label: making
                              ? S.current.model3dMaking
                              : hasModel
                                  ? S.current.model3dButton
                                  : S.current.create3dButton,
                          color: hasModel ? AppColors.cyan : AppColors.textSecondary,
                          filled: hasModel,
                          onTap: hasModel
                              ? () => _openViewer(artifact)
                              : (_isAiAnalyzing ? null : () => _generate3DForExisting(artifact)),
                        ),
                      ),
                    ],
                  ),
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }

  Widget _buildImagePlaceholder({required bool hasImage, required bool isUploading}) {
    return Container(
      height: 220,
      width: double.infinity,
      decoration: BoxDecoration(
        color: AppColors.surfaceLight,
        gradient: LinearGradient(
          colors: [AppColors.surfaceLight, AppColors.surface],
          begin: Alignment.topLeft,
          end: Alignment.bottomRight,
        ),
      ),
      child: isUploading
          ? const SizedBox.shrink()
          : Center(
              child: Column(
                mainAxisSize: MainAxisSize.min,
                children: [
                  Icon(
                    Icons.add_a_photo_outlined,
                    color: AppColors.textTertiary.withValues(alpha: 0.4),
                    size: 48,
                  ),
                  const SizedBox(height: 8),
                  Text(
                    S.current.addPhoto,
                    style: TextStyle(
                      color: AppColors.textTertiary.withValues(alpha: 0.5),
                      fontSize: 13,
                      fontWeight: FontWeight.w500,
                    ),
                  ),
                ],
              ),
            ),
    );
  }

  Widget _buildInfoTable(ArtifactModel artifact) {
    return Table(
      children: [
        TableRow(
          children: [
            _buildInfoItem(S.current.artifactType, S.current.translate(artifact.type)),
            _buildInfoItem(S.current.material, S.current.translate(artifact.material)),
          ],
        ),
        const TableRow(children: [SizedBox(height: 16), SizedBox(height: 16)]),
        TableRow(
          children: [
            _buildInfoItem(S.current.era, S.current.translate(artifact.era)),
            _buildInfoItem(S.current.condition, S.current.translate(artifact.condition), 
              color: conditionColor(artifact.condition)),
          ],
        ),
        if (artifact.hasDimensions) ...[
          const TableRow(children: [SizedBox(height: 16), SizedBox(height: 16)]),
          TableRow(
            children: [
              _buildInfoItem(S.current.dimensions, formatDimensions(artifact)),
              const SizedBox.shrink(),
            ],
          ),
        ],
      ],
    );
  }

  Widget _buildInfoItem(String label, String value, {Color? color}) {
    return SizedBox(
      width: 120,
      child: Column(
        crossAxisAlignment: CrossAxisAlignment.start,
        children: [
          Text(
            label.toUpperCase(),
            style: const TextStyle(
              color: AppColors.textTertiary,
              fontSize: 9,
              fontWeight: FontWeight.bold,
              letterSpacing: 1,
            ),
          ),
          const SizedBox(height: 4),
          Text(
            value,
            style: TextStyle(
              color: color ?? AppColors.textPrimary,
              fontSize: 14,
              fontWeight: FontWeight.w600,
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildActionButton({
    required IconData icon,
    required String label,
    required Color color,
    required bool filled,
    required VoidCallback? onTap,
    bool busy = false,
  }) {
    return Material(
      color: Colors.transparent,
      child: InkWell(
        onTap: onTap,
        borderRadius: BorderRadius.circular(12),
        child: Container(
          padding: const EdgeInsets.symmetric(vertical: 12),
          decoration: BoxDecoration(
            color: filled ? color.withValues(alpha: 0.1) : Colors.transparent,
            borderRadius: BorderRadius.circular(12),
            border: Border.all(
              color: filled ? color.withValues(alpha: 0.3) : AppColors.cardBorder,
              width: 1,
            ),
          ),
          child: Row(
            mainAxisAlignment: MainAxisAlignment.center,
            children: [
              if (busy)
                SizedBox(
                  width: 14,
                  height: 14,
                  child: CircularProgressIndicator(strokeWidth: 2, color: color),
                )
              else
                Icon(
                  icon,
                  size: 16,
                  color: filled ? color : AppColors.textTertiary,
                ),
              const SizedBox(width: 8),
              Flexible(
                child: Text(
                  label,
                  style: TextStyle(
                    color: filled ? color : AppColors.textTertiary,
                    fontSize: 10,
                    fontWeight: FontWeight.w700,
                    letterSpacing: 0.5,
                  ),
                ),
              ),
            ],
          ),
        ),
      ),
    );
  }
}

/// "120 × 95 × 110 мм" (length × width × height), or '' when not measured.
String formatDimensions(ArtifactModel artifact) {
  if (!artifact.hasDimensions) return '';
  String n(double v) => v.round().toString();
  return '${n(artifact.lengthMm!)} × ${n(artifact.widthMm!)} × ${n(artifact.heightMm!)} ${S.current.mm}';
}
