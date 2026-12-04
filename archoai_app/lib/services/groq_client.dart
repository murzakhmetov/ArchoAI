import 'dart:convert';

import 'package:flutter/foundation.dart';
import 'package:http/http.dart' as http;

/// Groq (OpenAI-compatible chat completions): the backup AI when Gemini fails.
class GroqClient {
  GroqClient({
    required this.apiKey,
    http.Client? client,
    this.textModel = defaultTextModel,
    this.visionModel = defaultVisionModel,
    this.timeout = const Duration(seconds: 60),
  }) : _client = client ?? http.Client();

  static const String defaultTextModel = 'openai/gpt-oss-120b';

  /// Reads images; also used for the JSON artifact analysis.
  static const String defaultVisionModel = 'qwen/qwen3.8-27b';

  static final Uri _endpoint = Uri.parse('https://api.groq.com/openai/v1/chat/completions');

  /// Groq refuses base64 images above 4 MB (encoded).
  static const int maxImageBytes = 3 * 1024 * 1024;

  final String apiKey;
  final String textModel;
  final String visionModel;
  final Duration timeout;
  final http.Client _client;

  bool get isConfigured => apiKey.trim().isNotEmpty;

  /// Free-text answer to [prompt].
  Future<String> generateText(String prompt) {
    return _complete({
      'model': textModel,
      'messages': [
        {'role': 'user', 'content': prompt},
      ],
    });
  }

  /// Answer about an image, asked to be one JSON object.
  Future<String> generateJsonFromImage(String prompt, Uint8List imageBytes, String mimeType) {
    if (imageBytes.length > maxImageBytes) {
      throw GroqException('Image too large for Groq (${imageBytes.length} bytes)');
    }
    return _complete({
      'model': visionModel,
      'response_format': {'type': 'json_object'},
      'messages': [
        {
          'role': 'user',
          'content': [
            {'type': 'text', 'text': prompt},
            {
              'type': 'image_url',
              'image_url': {'url': 'data:$mimeType;base64,${base64Encode(imageBytes)}'},
            },
          ],
        },
      ],
    });
  }

  Future<String> _complete(Map<String, dynamic> body) async {
    if (!isConfigured) throw GroqException('GROQ_API_KEY is not set');
    final response = await _client
        .post(
          _endpoint,
          headers: {
            'Authorization': 'Bearer ${apiKey.trim()}',
            'Content-Type': 'application/json',
          },
          body: jsonEncode(body),
        )
        .timeout(timeout);
    final decoded = _decode(response.body);
    if (response.statusCode != 200) {
      final error = decoded?['error'];
      final message = error is Map ? error['message'] : null;
      throw GroqException('Groq HTTP ${response.statusCode}${message == null ? '' : ': $message'}');
    }
    final choices = decoded?['choices'];
    final message = choices is List && choices.isNotEmpty && choices.first is Map ? choices.first['message'] : null;
    final content = message is Map ? message['content'] : null;
    final text = content is String ? stripThinking(content) : '';
    if (text.isEmpty) throw GroqException('Groq returned an empty answer');
    return text;
  }

  static Map<String, dynamic>? _decode(String body) {
    try {
      final value = jsonDecode(body);
      return value is Map<String, dynamic> ? value : null;
    } on FormatException {
      return null;
    }
  }

  /// Removes a `<think>…</think>` block some models put before the answer.
  @visibleForTesting
  static String stripThinking(String text) =>
      text.replaceAll(RegExp(r'<think>[\s\S]*?</think>', caseSensitive: false), '').trim();

  void close() => _client.close();
}

class GroqException implements Exception {
  GroqException(this.message);
  final String message;

  @override
  String toString() => message;
}
