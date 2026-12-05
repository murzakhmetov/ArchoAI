import 'dart:async';
import 'dart:convert';
import 'dart:typed_data';

import 'package:archoai_app/services/ai_service.dart';
import 'package:archoai_app/services/groq_client.dart';
import 'package:flutter_test/flutter_test.dart';
import 'package:http/http.dart' as http;
import 'package:http/testing.dart';

http.Response _answer(String content) => http.Response(
      jsonEncode({
        'choices': [
          {
            'message': {'role': 'assistant', 'content': content},
          },
        ],
      }),
      200,
    );

void main() {
  final image = Uint8List.fromList([1, 2, 3]);

  group('GroqClient', () {
    test('sends a text prompt to the text model with the key', () async {
      late Map<String, dynamic> sent;
      late http.Request request;
      final groq = GroqClient(
        apiKey: ' gsk_test ',
        client: MockClient((r) async {
          request = r;
          sent = jsonDecode(r.body) as Map<String, dynamic>;
          return _answer('  Hello  ');
        }),
      );

      expect(await groq.generateText('hi'), 'Hello');
      expect(request.url.toString(), 'https://api.groq.com/openai/v1/chat/completions');
      expect(request.headers['Authorization'], 'Bearer gsk_test');
      expect(sent['model'], GroqClient.defaultTextModel);
      expect(sent['messages'], [
        {'role': 'user', 'content': 'hi'},
      ]);
    });

    test('sends the image as a data URL to the vision model, JSON mode', () async {
      late Map<String, dynamic> sent;
      final groq = GroqClient(
        apiKey: 'k',
        client: MockClient((r) async {
          sent = jsonDecode(r.body) as Map<String, dynamic>;
          return _answer('{"name":"Vase"}');
        }),
      );

      expect(await groq.generateJsonFromImage('describe', image, 'image/png'), '{"name":"Vase"}');
      expect(sent['model'], GroqClient.defaultVisionModel);
      expect(sent['response_format'], {'type': 'json_object'});
      final parts = (sent['messages'] as List).first['content'] as List;
      expect(parts[1]['image_url']['url'], 'data:image/png;base64,AQID');
    });

    test('drops a <think> block before the answer', () {
      expect(GroqClient.stripThinking('<think>\nhmm\n</think>\n\nAnswer'), 'Answer');
    });

    test('HTTP errors and empty answers throw GroqException', () async {
      final failing = GroqClient(
        apiKey: 'k',
        client: MockClient((_) async => http.Response('{"error":{"message":"rate limit"}}', 429)),
      );
      await expectLater(
        failing.generateText('x'),
        throwsA(isA<GroqException>().having((e) => e.message, 'message', contains('rate limit'))),
      );

      final empty = GroqClient(apiKey: 'k', client: MockClient((_) async => _answer('  ')));
      await expectLater(empty.generateText('x'), throwsA(isA<GroqException>()));
    });

    test('without a key nothing is sent', () async {
      var calls = 0;
      final groq = GroqClient(apiKey: ' ', client: MockClient((_) async {
        calls++;
        return _answer('x');
      }));
      expect(groq.isConfigured, isFalse);
      await expectLater(groq.generateText('x'), throwsA(isA<GroqException>()));
      expect(calls, 0);
    });
  });

  group('AiService fallback to Groq', () {
    GroqClient groqAnswering(String content, {void Function()? onCall}) => GroqClient(
          apiKey: 'k',
          client: MockClient((_) async {
            onCall?.call();
            return _answer(content);
          }),
        );

    test('Gemini works: Groq is not called', () async {
      var groqCalls = 0;
      final ai = AiService(
        groq: groqAnswering('from groq', onCall: () => groqCalls++),
        geminiText: (_) async => 'from gemini',
      );
      expect(await ai.askAiQuestion('q', 'ctx'), 'from gemini');
      expect(groqCalls, 0);
    });

    test('Gemini throws: chat, insight and global analysis come from Groq', () async {
      final ai = AiService(
        groq: groqAnswering('from groq'),
        geminiText: (_) async => throw Exception('503 overloaded'),
      );
      expect(await ai.askAiQuestion('q', 'ctx'), 'from groq');
      expect(
        await ai.getComprehensiveInsight(targetMetric: 'T', allMetricsSummary: {'t': 20}),
        'from groq',
      );
      expect(
        await ai.getGlobalAnalysis(environmentSummary: {'t': 20}, artifactsSummary: const []),
        'from groq',
      );
    });

    test('Gemini returns an empty answer: Groq answers', () async {
      final ai = AiService(groq: groqAnswering('from groq'), geminiText: (_) async => '  ');
      expect(await ai.askAiQuestion('q', 'ctx'), 'from groq');
    });

    test('Gemini analysis fails or is not JSON: the analysis comes from Groq', () async {
      for (final gemini in <GeminiImageJson>[
        (_, _, _) async => throw Exception('quota'),
        (_, _, _) async => 'not json',
      ]) {
        final ai = AiService(
          groq: groqAnswering('{"name":"Bronze spear","crack_percentage":"12%"}'),
          geminiImageJson: gemini,
        );
        final result = await ai.analyzeArtifact(image);
        expect(result['name'], 'Bronze spear');
        expect(result['crack_percentage'], 12.0);
      }
    });

    test('Gemini hangs: after the timeout Groq answers', () async {
      final ai = AiService(
        groq: groqAnswering('from groq'),
        geminiText: (_) => Completer<String?>().future,
        geminiImageJson: (_, _, _) => Completer<String?>().future,
        geminiTimeout: const Duration(milliseconds: 20),
      );
      expect(await ai.askAiQuestion('q', 'ctx'), 'from groq');
    });

    test('Gemini analysis hangs: after the timeout Groq analyses the photo', () async {
      final ai = AiService(
        groq: groqAnswering('{"name":"Coin"}'),
        geminiImageJson: (_, _, _) => Completer<String?>().future,
        geminiTimeout: const Duration(milliseconds: 20),
      );
      expect((await ai.analyzeArtifact(image))['name'], 'Coin');
    });

    test('both fail: the error names both', () async {
      final ai = AiService(
        groq: GroqClient(
          apiKey: 'k',
          client: MockClient((_) async => http.Response('{"error":{"message":"bad key"}}', 401)),
        ),
        geminiText: (_) async => throw Exception('quota'),
        geminiImageJson: (_, _, _) async => throw Exception('quota'),
      );
      final answer = await ai.askAiQuestion('q', 'ctx');
      expect(answer, contains('quota'));
      expect(answer, contains('bad key'));
      await expectLater(
        ai.analyzeArtifact(image),
        throwsA(predicate((e) => e.toString().contains('quota') && e.toString().contains('bad key'))),
      );
    });
  });

  group('AiService without a Groq key (as before)', () {
    test('Gemini error is passed on, empty answer gives the old message', () async {
      expect(
        await AiService(geminiText: (_) async => throw Exception('quota')).askAiQuestion('q', 'c'),
        allOf(startsWith('Error connecting to AI advisor'), contains('quota')),
      );
      final empty = AiService(geminiText: (_) async => null);
      expect(await empty.askAiQuestion('q', 'c'), 'I could not process that question.');
      expect(
        await empty.getComprehensiveInsight(targetMetric: 'T', allMetricsSummary: const {}),
        'Analysis unavailable.',
      );
      expect(
        await empty.getGlobalAnalysis(environmentSummary: const {}, artifactsSummary: const []),
        'Global analysis unavailable.',
      );
    });

    test('a slow Gemini call within the limit is not cut off', () async {
      final ai = AiService(
        geminiText: (_) => Future.delayed(const Duration(milliseconds: 60), () => 'late answer'),
        geminiTimeout: const Duration(milliseconds: 10),
      );
      expect(await ai.askAiQuestion('q', 'c'), 'late answer');
    });

    // app-10: without Groq a stalled request never ended, so the chat stayed in
    // "typing" and the analysis overlay never went away.
    test('a Gemini call that never answers ends with a Russian message', () async {
      final ai = AiService(
        geminiText: (_) => Completer<String?>().future,
        geminiImageJson: (_, _, _) => Completer<String?>().future,
        geminiTimeoutWithoutBackup: const Duration(milliseconds: 20),
      );
      expect(await ai.askAiQuestion('q', 'c'), 'ИИ не ответил вовремя. Проверьте интернет и повторите запрос.');
      expect(
        await ai.getComprehensiveInsight(targetMetric: 'T', allMetricsSummary: const {}),
        contains('не ответил'),
      );
      expect(
        await ai.getGlobalAnalysis(environmentSummary: const {}, artifactsSummary: const []),
        contains('не ответил'),
      );
      await expectLater(ai.analyzeArtifact(image), throwsA(isA<AiTimeoutException>()));
    });

    test('the limit without Groq is 90 s by default', () {
      expect(AiService().geminiTimeoutWithoutBackup, const Duration(seconds: 90));
    });
  });
}
