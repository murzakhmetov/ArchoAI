import 'dart:io';
import 'dart:convert';
import 'package:flutter/foundation.dart';
import 'package:flutter/material.dart';
import 'package:model_viewer_plus/model_viewer_plus.dart';
import '../../config/app_colors.dart';
import '../../config/localization.dart';
import '../../models/artifact_model.dart';
import '../../models/model_progress.dart';
import '../../services/tripo_service.dart';
import '../../services/local_storage_service.dart';
import '../../services/model_storage.dart';
import '../../services/supabase_service.dart';
import 'package:share_plus/share_plus.dart';
import '../../services/redact.dart';

class ModelViewerScreen extends StatefulWidget {
  final ArtifactModel artifact;

  /// The live copy of the artifact's row. The artifacts screen updates it on
  /// every realtime change, so a model the scanner adds later reaches this
  /// screen. Null: the screen shows [artifact] as it is.
  final ValueListenable<ArtifactModel>? liveArtifact;

  /// True while the scanner is still making the model of the given row.
  final bool Function(ArtifactModel row)? isModelBeingMade;

  /// Builds the 3D view; tests pass a fake because the real one is a WebView.
  final Widget Function(String src, String alt)? modelBuilder;

  const ModelViewerScreen({
    super.key,
    required this.artifact,
    this.liveArtifact,
    this.isModelBeingMade,
    this.modelBuilder,
  });

  @override
  State<ModelViewerScreen> createState() => _ModelViewerScreenState();
}

class _ModelViewerScreenState extends State<ModelViewerScreen> {
  bool _isDownloading = false;
  bool _isDownloaded = false;
  String? _localPath;
  late ArtifactModel _artifact = widget.liveArtifact?.value ?? widget.artifact;
  bool _isLoadingLocal = false;
  String? _base64Model;

  @override
  void initState() {
    super.initState();
    widget.liveArtifact?.addListener(_onLiveRow);
    _checkLocalModel();
    debugPrint('3D MODEL VIEWER: Initializing with ${_artifact.name}');
  }

  /// A new copy of the row arrived: the model link, the task or the status
  /// may have changed. The viewer reads them from _artifact.
  void _onLiveRow() {
    if (!mounted) return;
    setState(() => _artifact = widget.liveArtifact!.value);
  }

  @override
  void dispose() {
    widget.liveArtifact?.removeListener(_onLiveRow);
    super.dispose();
  }

  /// The scanner owns the model of this row and has not finished yet.
  bool get _modelBeingMade =>
      _base64Model == null && (widget.isModelBeingMade?.call(_artifact) ?? false);

  Future<void> _checkLocalModel() async {
    final hasLocal = await LocalStorageService.instance.modelExists(_artifact.id);
    if (hasLocal) {
      final path = await LocalStorageService.instance.getModelSavePath(_artifact.id);
      if (mounted) {
        setState(() {
          _isDownloaded = true;
          _localPath = path;
        });
        _loadLocalAsBase64(path);
      }
    }
  }

  Future<void> _loadLocalAsBase64(String path) async {
    setState(() => _isLoadingLocal = true);
    try {
      final file = File(path);
      if (await file.exists()) {
        // A small model is inlined (the proven path). A big one is handed to
        // the viewer as a file:// link: a base64 copy of tens of MB can leave
        // the WebView white or get the app killed on a mid-range phone.
        final String source;
        if (inlineLocalModel(await file.length())) {
          final bytes = await file.readAsBytes();
          source = 'data:model/gltf-binary;base64,${base64Encode(bytes)}';
        } else {
          source = localModelFileUri(path);
        }
        if (mounted) {
          setState(() {
            _base64Model = source;
            _isLoadingLocal = false;
          });
        }
      } else if (mounted) {
        // The file vanished: stop the spinner and fall back to the network URL.
        setState(() => _isLoadingLocal = false);
      }
    } catch (e) {
      debugPrint('Error loading local model as base64: $e');
      if (mounted) setState(() => _isLoadingLocal = false);
    }
  }

  // The old on-demand upload from this screen (_repairArtifactWithUpload) is gone on purpose. The only
  // cloud upload left here is the best-effort copy of a model that was just recovered from its Tripo
  // task (see _downloadModel): it stores the file in the Supabase model batches so that other
  // devices can open it too. Remove that block to keep this screen strictly local.

  Future<void> _downloadModel() async {
    final modelUrl = _artifact.modelUrl;
    final taskId = _artifact.tripoTaskId;
    if ((modelUrl == null && taskId == null) || _isDownloading) return;

    setState(() => _isDownloading = true);

    try {
      final savePath = await LocalStorageService.instance
          .getModelSavePath(_artifact.id);

      if (taskId != null) {
        // Tripo links expire: when the stored one fails, the task hands out a
        // fresh one (and it also recovers a model that has no link stored).
        await TripoService.instance
            .downloadTaskModel(taskId, savePath, knownUrl: modelUrl);
      } else {
        await TripoService.instance.downloadModel(modelUrl!, savePath);
      }

      // The file is on the device now. The records below are bookkeeping and
      // must not turn a good download into an error. The device path is
      // deliberately not written to Supabase: it is meaningless on every other
      // device, and artifacts created in the scanner have no row there at all.
      try {
        await LocalStorageService.instance
            .clearTripoTaskId(_artifact.id);
        await LocalStorageService.instance.saveArtifact(_artifact
            .copyWith(localModelPath: savePath, clearTripoTaskId: true));
      } catch (e) {
        debugPrint('Viewer: could not update the local records: $e');
      }

      if (!mounted) return;
      setState(() {
        _isDownloading = false;
        _isDownloaded = true;
        _localPath = savePath;
      });
      // Show the saved file from now on: the Tripo link will expire.
      _loadLocalAsBase64(savePath);

      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(S.current.viewerSavedSnack),
          backgroundColor: AppColors.mint.withValues(alpha: 0.9),
        ),
      );

      // A model recovered from its Tripo task never reached the cloud: copy it
      // now so other devices can open it. Best effort, the file is safe locally.
      // Nothing below uses the context or the state, so it may outlive the screen.
      final artifactId = _artifact.id;
      if (taskId != null && isDatabaseId(artifactId)) {
        try {
          final stored = await SupabaseService.instance.uploadArtifactModel(
            artifactId,
            savePath,
            tripoTaskId: taskId,
          );
          await SupabaseService.instance.attachModelToArtifact(artifactId, stored);
        } catch (e) {
          debugPrint('Viewer: cloud copy of the recovered model failed: $e');
        }
      }
    } catch (e) {
      if (e is TripoException && e.taskFailed) {
        // Nothing can be recovered from this task any more.
        _taskGone = true;
        try {
          await LocalStorageService.instance
              .clearTripoTaskId(_artifact.id);
        } catch (_) {}
      }
      if (!mounted) return;
      setState(() => _isDownloading = false);
      ScaffoldMessenger.of(context).showSnackBar(
        SnackBar(
          content: Text(S.current.viewerDownloadFailed(redactSecrets(e))),
          backgroundColor: AppColors.red.withValues(alpha: 0.9),
        ),
      );
    }
  }

  Future<void> _shareModel() async {
    if (_localPath == null) return;
    
    final file = XFile(_localPath!);
    await Share.shareXFiles(
      [file],
      text: '3D Model of ${_artifact.name}',
      subject: 'ArchoAI 3D Artifact Export',
    );
  }

  // Set when Tripo reported the stored task as failed/cancelled/expired.
  bool _taskGone = false;

  /// A stored link or a stored (still alive) Tripo task can deliver the model.
  /// Never while the scanner makes the model: it owns the Tripo task, and a
  /// download here would upload the same model twice.
  bool get _canDownload =>
      !_modelBeingMade &&
      (_artifact.modelUrl != null ||
          (_artifact.tripoTaskId != null && !_taskGone));

  String get _modelSource =>
      viewerModelSource(localSource: _base64Model, row: _artifact);

  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: AppColors.background,
      appBar: AppBar(
        backgroundColor: AppColors.background,
        leading: IconButton(
          icon: const Icon(Icons.arrow_back_ios_new_rounded, size: 20),
          onPressed: () => Navigator.of(context).pop(),
        ),
        title: Column(
          children: [
            Text(
              S.current.viewerTitle,
              style: const TextStyle(
                fontSize: 10,
                fontWeight: FontWeight.w600,
                letterSpacing: 2,
                color: AppColors.textSecondary,
              ),
            ),
            const SizedBox(height: 2),
            Text(
              _artifact.name,
              style: const TextStyle(
                fontSize: 16,
                fontWeight: FontWeight.w600,
                color: AppColors.textPrimary,
              ),
            ),
          ],
        ),
        actions: [
          // Download button
          if (_canDownload)
            IconButton(
              icon: _isDownloading
                  ? const SizedBox(
                      width: 20,
                      height: 20,
                      child: CircularProgressIndicator(
                        strokeWidth: 2,
                        valueColor: AlwaysStoppedAnimation(AppColors.cyan),
                      ),
                    )
                  : Icon(
                      _isDownloaded
                          ? Icons.download_done_rounded
                          : Icons.download_rounded,
                      color: _isDownloaded ? AppColors.mint : AppColors.cyan,
                    ),
              onPressed: _isDownloading || _isDownloaded
                  ? null
                  : _downloadModel,
            ),
          
          if (_isDownloaded)
            IconButton(
              icon: const Icon(Icons.share_rounded, color: AppColors.cyan),
              onPressed: _shareModel,
            ),
        ],
      ),
      body: Column(
        children: [
          // 3D Viewer
          Expanded(
            child: Container(
              margin: const EdgeInsets.all(12),
              decoration: BoxDecoration(
                color: AppColors.surface,
                borderRadius: BorderRadius.circular(16),
                border: Border.all(
                  color: AppColors.cardBorder,
                  width: 1,
                ),
              ),
              child: ClipRRect(
                borderRadius: BorderRadius.circular(15),
                child: _modelSource.isNotEmpty
                    ? Stack(
                        children: [
                          KeyedSubtree(
                            key: ValueKey(_modelSource),
                            child: widget.modelBuilder?.call(_modelSource, _artifact.name) ??
                                ModelViewer(
                                  src: _modelSource,
                                  alt: _artifact.name,
                                  autoPlay: true,
                                  autoRotate: true,
                                  cameraControls: true,
                                  backgroundColor: AppColors.surface,
                                  shadowIntensity: 0.5,
                                ),
                          ),
                          // Diagnostic overlay (hidden by default, can be seen in code)
                          /*
                          Positioned(
                            bottom: 10,
                            left: 10,
                            child: Text(
                              'Src: ${_modelSource.substring(0, _modelSource.length > 30 ? 30 : _modelSource.length)}...',
                              style: TextStyle(fontSize: 8, color: Colors.white.withOpacity(0.3)),
                            ),
                          ),
                          */
                        ],
                      )
                    : ((_isDownloading || _isLoadingLocal) 
                        ? Center(
                            child: Column(
                              mainAxisAlignment: MainAxisAlignment.center,
                              children: [
                                const CircularProgressIndicator(color: AppColors.cyan),
                                const SizedBox(height: 16),
                                Text(
                                  S.current.viewerLoading,
                                  style: const TextStyle(
                                    color: AppColors.textSecondary,
                                    fontSize: 10,
                                    letterSpacing: 1,
                                    fontWeight: FontWeight.w600,
                                  ),
                                ),
                              ],
                            ),
                          )
                        : _modelBeingMade
                        ? Center(
                            child: Padding(
                              padding: const EdgeInsets.symmetric(horizontal: 24),
                              child: Column(
                                mainAxisAlignment: MainAxisAlignment.center,
                                children: [
                                  const CircularProgressIndicator(color: AppColors.cyan),
                                  const SizedBox(height: 16),
                                  Text(
                                    S.current.viewerModelMaking,
                                    textAlign: TextAlign.center,
                                    style: const TextStyle(color: AppColors.textSecondary),
                                  ),
                                ],
                              ),
                            ),
                          )
                        : Center(
                            child: Text(
                              _canDownload
                                  ? S.current.viewerNotSaved
                                  : S.current.viewerNoSource,
                              textAlign: TextAlign.center,
                              style: const TextStyle(color: AppColors.textSecondary),
                            ),
                          )),
              ),
            ),
          ),

          // Info bar
          Container(
            padding: const EdgeInsets.fromLTRB(20, 16, 20, 32),
            decoration: BoxDecoration(
              color: AppColors.surface,
              border: Border(
                top: BorderSide(color: AppColors.cardBorder, width: 0.5),
              ),
            ),
            child: Column(
              children: [
                // Controls hint
                Row(
                  mainAxisAlignment: MainAxisAlignment.center,
                  children: [
                    _buildControlHint(Icons.touch_app_outlined, S.current.hintRotate),
                    const SizedBox(width: 24),
                    _buildControlHint(Icons.pinch_outlined, S.current.hintZoom),
                    const SizedBox(width: 24),
                    _buildControlHint(Icons.open_with_rounded, S.current.hintPan),
                  ],
                ),
                const SizedBox(height: 16),

                // Download button (large)
                if (!_isDownloaded && _canDownload)
                  SizedBox(
                    width: double.infinity,
                    height: 50,
                    child: ElevatedButton.icon(
                      onPressed: _isDownloading ? null : _downloadModel,
                      icon: _isDownloading
                          ? const SizedBox(
                              width: 18,
                              height: 18,
                              child: CircularProgressIndicator(
                                strokeWidth: 2,
                                valueColor: AlwaysStoppedAnimation(
                                  AppColors.background,
                                ),
                              ),
                            )
                          : const Icon(Icons.download_rounded, size: 20),
                      label: Text(
                        _isDownloading ? S.current.viewerDownloading : S.current.viewerSave,
                        style: const TextStyle(
                          letterSpacing: 1,
                          fontWeight: FontWeight.w700,
                        ),
                      ),
                      style: ElevatedButton.styleFrom(
                        backgroundColor: AppColors.cyan,
                        foregroundColor: AppColors.background,
                        shape: RoundedRectangleBorder(
                          borderRadius: BorderRadius.circular(12),
                        ),
                      ),
                    ),
                  ),

                if (_isDownloaded)
                  Container(
                    padding: const EdgeInsets.symmetric(
                      horizontal: 16,
                      vertical: 10,
                    ),
                    decoration: BoxDecoration(
                      color: AppColors.mint.withValues(alpha: 0.1),
                      borderRadius: BorderRadius.circular(12),
                      border: Border.all(
                        color: AppColors.mint.withValues(alpha: 0.3),
                        width: 0.5,
                      ),
                    ),
                    child: Row(
                      mainAxisAlignment: MainAxisAlignment.center,
                      children: [
                        const Icon(
                          Icons.check_circle_outline_rounded,
                          color: AppColors.mint,
                          size: 18,
                        ),
                        const SizedBox(width: 8),
                        Text(
                          S.current.viewerSaved,
                          style: const TextStyle(
                            color: AppColors.mint,
                            fontSize: 12,
                            fontWeight: FontWeight.w700,
                            letterSpacing: 1,
                          ),
                        ),
                      ],
                    ),
                  ),
              ],
            ),
          ),
        ],
      ),
    );
  }

  Widget _buildControlHint(IconData icon, String label) {
    return Column(
      children: [
        Icon(icon, color: AppColors.textTertiary, size: 20),
        const SizedBox(height: 4),
        Text(
          label.toUpperCase(),
          style: const TextStyle(
            color: AppColors.textTertiary,
            fontSize: 9,
            fontWeight: FontWeight.w600,
            letterSpacing: 1,
          ),
        ),
      ],
    );
  }
}
