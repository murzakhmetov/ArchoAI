import 'dart:async';

import 'package:flutter/foundation.dart';
import 'package:flutter_dotenv/flutter_dotenv.dart';
import 'package:google_generative_ai/google_generative_ai.dart';
import 'dart:convert';

import '../config/localization.dart';
import 'groq_client.dart';
import 'redact.dart';

/// Gemini answer to a text prompt (tests replace it).
typedef GeminiText = Future<String?> Function(String prompt);

/// Gemini JSON answer about an image (tests replace it).
typedef GeminiImageJson = Future<String?> Function(String prompt, Uint8List imageBytes, String mimeType);

/// A Gemini request got no answer in time. The message is shown to the user
/// (Russian by default) and ends the wait, so the chat and the analysis can be
/// started again.
class AiTimeoutException implements Exception {
  const AiTimeoutException();

  @override
  String toString() => S.current.aiNoAnswer;
}

/// Gemini first; when a Gemini call fails, the same request goes to Groq
/// (GROQ_API_KEY in .env). Without a Groq key the Gemini error stays.
class AiService {
  AiService({
    GroqClient? groq,
    GeminiText? geminiText,
    GeminiImageJson? geminiImageJson,
    this.geminiTimeout = const Duration(seconds: 25),
    this.geminiTimeoutWithoutBackup = const Duration(seconds: 90),
  })  : _groqOverride = groq,
        _geminiTextOverride = geminiText,
        _geminiImageOverride = geminiImageJson;

  static const String _modelName = 'gemini-3.1-flash-lite';

  static String get _apiKey {
    final key = _env('GEMINI_API_KEY');
    return key.isNotEmpty ? key : const String.fromEnvironment('GEMINI_API_KEY', defaultValue: '');
  }

  /// A Gemini call that hangs this long counts as failed, so Groq answers.
  final Duration geminiTimeout;

  /// Without Groq there is nobody to take over, so the wait is longer, but
  /// it still ends: google_generative_ai has no request timeout of its own.
  final Duration geminiTimeoutWithoutBackup;

  static String _env(String name) =>
      ((dotenv.isInitialized ? dotenv.env[name] : null) ?? '').trim();

  final GroqClient? _groqOverride;
  final GeminiText? _geminiTextOverride;
  final GeminiImageJson? _geminiImageOverride;
  GroqClient? _groqFromEnv;

  GroqClient? get _groq {
    if (_groqOverride != null) return _groqOverride;
    final key = _env('GROQ_API_KEY');
    if (key.isEmpty) return null;
    if (_groqFromEnv?.apiKey != key) _groqFromEnv = GroqClient(apiKey: key);
    return _groqFromEnv;
  }

  GenerativeModel? _chatModel;
  GenerativeModel? _jsonModel;
  String? _modelKey;

  /// Free-text model, created once per API key instead of on every call.
  GenerativeModel get _model {
    _syncModels();
    return _chatModel!;
  }

  /// Model that is asked to answer with a JSON document only.
  GenerativeModel get _structuredModel {
    _syncModels();
    return _jsonModel!;
  }

  void _syncModels() {
    final key = _apiKey;
    if (key.isEmpty) {
      throw Exception('GEMINI_API_KEY is not set. Add it to the .env file.');
    }
    if (_modelKey == key && _chatModel != null && _jsonModel != null) return;
    _modelKey = key;
    _chatModel = GenerativeModel(model: _modelName, apiKey: key);
    _jsonModel = GenerativeModel(
      model: _modelName,
      apiKey: key,
      generationConfig: GenerationConfig(responseMimeType: 'application/json'),
    );
  }

  Future<Map<String, dynamic>> analyzeArtifact(
    Uint8List imageBytes, {
    String mimeType = 'image/jpeg',
  }) async {
    const prompt = '''
Analyze this archaeological artifact from the image.
Provide the analysis in VALID JSON format with exactly these keys:
- name: (A descriptive name in English)
- type: (Ceramics, Weapon, Jewelry, Coin, Tool, etc. in English)
- material: (Clay, Bronze, Gold, Stone, etc. in English)
- era: (The estimated historical period or century in English, e.g., "6th Century BC")
- purpose: (What it was used for, brief in English)
- condition: (Good, Fair, Poor, or Critical based on visible damage)
- crack_percentage: (Estimate the percentage of visible surface cracks as a number between 0 and 100)

Return ONLY the JSON object.
''';

    try {
      return await _withFallback(
        'Artifact analysis',
        () async => normalizeAnalysis(parseJsonObject(await _geminiImageJson(prompt, imageBytes, mimeType))),
        (groq) async => normalizeAnalysis(parseJsonObject(await groq.generateJsonFromImage(prompt, imageBytes, mimeType))),
      );
    } catch (e) {
      debugPrint('AI Analysis Error: $e');
      // The timeout message is complete and readable; the screen puts its own
      // prefix before it.
      if (e is AiTimeoutException) rethrow;
      throw Exception('Failed to analyze artifact: $e');
    }
  }

  /// Extracts the JSON object from a model answer. Tolerates markdown fences
  /// and prose around the object. Throws [FormatException] when there is none.
  @visibleForTesting
  static Map<String, dynamic> parseJsonObject(String? text) {
    final source = (text ?? '').trim();
    final start = source.indexOf('{');
    final end = source.lastIndexOf('}');
    if (start < 0 || end <= start) {
      throw const FormatException('The AI answer did not contain a JSON object.');
    }
    final decoded = jsonDecode(source.substring(start, end + 1));
    if (decoded is! Map) {
      throw const FormatException('The AI answer was not a JSON object.');
    }
    return Map<String, dynamic>.from(decoded);
  }

  /// Keeps only the columns of the `artifacts` table that the analysis fills,
  /// with safe types: extra keys would make the insert fail, and a value such
  /// as "12%" in `crack_percentage` would break parsing of the stored row.
  @visibleForTesting
  static Map<String, dynamic> normalizeAnalysis(Map<String, dynamic> raw) {
    String text(String key, String fallback) {
      final value = raw[key];
      final cleaned = value == null ? '' : value.toString().trim();
      return cleaned.isEmpty ? fallback : cleaned;
    }

    double crackPercentage() {
      final value = raw['crack_percentage'];
      final parsed = value is num
          ? value.toDouble()
          : double.tryParse(
              value.toString().replaceAll('%', '').replaceAll(',', '.').trim());
      if (parsed == null || parsed.isNaN || parsed.isInfinite) return 0.0;
      return parsed.clamp(0.0, 100.0).toDouble();
    }

    return {
      'name': text('name', 'Unnamed artifact'),
      'type': text('type', 'Unknown'),
      'material': text('material', 'Unknown'),
      'era': text('era', 'Unknown'),
      'purpose': text('purpose', 'Unknown'),
      'condition': text('condition', 'Stable'),
      'crack_percentage': crackPercentage(),
    };
  }

  /// [period] is the time the summary really covers, e.g. "the last 20 min
  /// (3 readings)".
  Future<String> getComprehensiveInsight({
    required String targetMetric,
    required Map<String, dynamic> allMetricsSummary,
    String period = 'the last 24 hours',
  }) async {
    final prompt = '''
You are the ArchoAI Senior Conservator. You have access to the museum's environmental database.
Analyze the following environmental summary for $period:

TARGET ANALYSIS: $targetMetric

FULL SENSOR CONTEXT:
${allMetricsSummary.entries.map((e) => '- ${e.key}: ${e.value}').join('\n')}

Archaeological Safety Ratios:
- Ceramics/Wood: Needs 18-22°C and 40-50% RH.
- Metals: Needs <35% RH to prevent oxidation.
- Organic (Paper/Leather): Needs strict 50% RH, any fluctuation is dangerous.

Instruction:
1. Provide a professional assessment.
2. Focus on $targetMetric, but correlate it with other metrics (e.g., "if temp rose, explain how it affected RH").
3. Identify any "Invisible Threats" based on the data.
4. Keep it concise (3-4 sentences total). Do not use lists.
''';

    try {
      return await _text(prompt, emptyMessage: 'Analysis unavailable.');
    } on AiTimeoutException catch (e) {
      return e.toString();
    } catch (e) {
      return 'AI Error: ${redactSecrets(e)}';
    }
  }

  Future<String> getGlobalAnalysis({
    required Map<String, dynamic> environmentSummary,
    required List<Map<String, dynamic>> artifactsSummary,
  }) async {
    final prompt = '''
You are the ArchoAI Museum Director Assistant. You have full access to the collection database and sensor network.

ENVIRONMENTAL STATUS (24H):
${environmentSummary.entries.map((e) => '- ${e.key}: ${e.value}').join('\n')}

COLLECTION STATUS:
${artifactsSummary.map((a) => '- ${a['name']} (${a['type']}): Condition ${a['condition']}, Cracks ${a['crack_percentage']}%').join('\n')}

Instruction:
Provide a high-level strategic overview of the museum's current state.
Highlight any correlations between climate and artifact degradation.
Suggest priority actions for the conservation team.
Be professional, analytical, and concise.
''';

    try {
      return await _text(prompt, emptyMessage: 'Global analysis unavailable.');
    } on AiTimeoutException catch (e) {
      return e.toString();
    } catch (e) {
      return 'AI Error: ${redactSecrets(e)}';
    }
  }

  Future<String> askAiQuestion(String question, String context) async {
    final prompt = 'Context: $context\n\nQuestion: $question\n\nProvide professional archaeological advice based on the context above. Be concise and helpful.';
    try {
      return await _text(prompt, emptyMessage: 'I could not process that question.');
    } on AiTimeoutException catch (e) {
      return e.toString();
    } catch (e) {
      return 'Error connecting to AI advisor: ${redactSecrets(e)}';
    }
  }

  bool get _hasBackup => _groq?.isConfigured ?? false;

  /// Every Gemini call has a limit: short when Groq can answer instead,
  /// longer when it cannot.
  Future<T> _limited<T>(Future<T> call) => call.timeout(
        _hasBackup ? geminiTimeout : geminiTimeoutWithoutBackup,
        onTimeout: () => throw const AiTimeoutException(),
      );

  /// Text answer: Gemini, else Groq. Throws when both fail. An empty Gemini
  /// answer without a backup gives [emptyMessage], as before Groq existed.
  Future<String> _text(String prompt, {required String emptyMessage}) => _withFallback(
        'AI text',
        () async {
          final text = await _geminiText(prompt);
          if (text != null && text.trim().isNotEmpty) return text;
          if (!_hasBackup) return emptyMessage;
          throw Exception('Gemini returned an empty answer');
        },
        (groq) => groq.generateText(prompt),
      );

  Future<String?> _geminiText(String prompt) async {
    final override = _geminiTextOverride;
    if (override != null) return _limited(override(prompt));
    final response = await _limited(_model.generateContent([Content.text(prompt)]));
    return response.text;
  }

  Future<String?> _geminiImageJson(String prompt, Uint8List imageBytes, String mimeType) async {
    final override = _geminiImageOverride;
    if (override != null) return _limited(override(prompt, imageBytes, mimeType));
    final response = await _limited(_structuredModel.generateContent([
      Content.multi([TextPart(prompt), DataPart(mimeType, imageBytes)]),
    ]));
    return response.text;
  }

  Future<T> _withFallback<T>(
    String what,
    Future<T> Function() gemini,
    Future<T> Function(GroqClient groq) groq,
  ) async {
    try {
      return await gemini();
    } catch (geminiError) {
      final backup = _groq;
      if (backup == null || !backup.isConfigured) rethrow;
      debugPrint('$what: Gemini failed ($geminiError), using Groq');
      try {
        return await groq(backup);
      } catch (groqError) {
        throw Exception('Gemini: $geminiError; Groq: $groqError');
      }
    }
  }
}
