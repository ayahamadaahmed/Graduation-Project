import 'package:dio/dio.dart';

import '../../../core/config/app_config.dart';
import '../../../core/network/api_exception.dart';
import 'assistant_models.dart';

/// The ONE seam between the app and the AI developer's agents.
///
/// The app never calls an LLM itself and never holds an AI key: it sends the
/// patient's text to a service and shows what comes back. When the real
/// contract is confirmed, only [HttpAssistantGateway] changes.
abstract class AssistantGateway {
  Future<String> conversationId();
  Future<List<ChatMessage>> history();
  Future<ChatMessage> send(String text);
}

/// Talks to the AI service through one thin adapter.
///
/// TODO(ai-developer): confirm the path, the request body and the response
/// shape. Everything that has to change is in this class.
class HttpAssistantGateway implements AssistantGateway {
  HttpAssistantGateway({Dio? dio})
      : _dio = dio ??
            Dio(BaseOptions(
              baseUrl: AppConfig.agentBaseUrl,
              connectTimeout: AppConfig.connectTimeout,
              receiveTimeout: AppConfig.receiveTimeout,
              headers: {'Accept': 'application/json'},
            ));

  final Dio _dio;

  // ---- the single place that names the AI service contract ----------------
  static const String conversationsPath = '/api/v1/assistant/conversations';
  static const String messagePath = '/api/v1/assistant/messages';
  // ------------------------------------------------------------------------

  String? _conversation;

  @override
  Future<String> conversationId() async {
    if (_conversation != null) return _conversation!;
    final r = await _dio.post(conversationsPath, data: {'channel': 'patient_app'});
    final data = r.data is Map ? Map<String, dynamic>.from(r.data as Map) : <String, dynamic>{};
    _conversation = (data['id'] ?? data['conversation_id'] ?? '').toString();
    if (_conversation!.isEmpty) {
      throw ApiException(code: 'assistant-bad-response', message: 'No conversation id.');
    }
    return _conversation!;
  }

  @override
  Future<List<ChatMessage>> history() async {
    final id = await conversationId();
    final r = await _dio.get('$conversationsPath/$id/messages');
    final raw = r.data is Map ? (r.data as Map)['items'] : r.data;
    return ((raw as List?) ?? const [])
        .map((e) => ChatMessage.fromJson(Map<String, dynamic>.from(e as Map)))
        .toList();
  }

  @override
  Future<ChatMessage> send(String text) async {
    final id = await conversationId();
    final r = await _dio.post(messagePath, data: {
      'conversation_id': id,
      'text': text,
    });
    final data = r.data is Map ? Map<String, dynamic>.from(r.data as Map) : <String, dynamic>{};
    final reply = data['reply'] is Map ? Map<String, dynamic>.from(data['reply'] as Map) : data;
    return ChatMessage.fromJson(reply);
  }
}

/// Used when no AI service address is configured. It never invents a reply.
class UnavailableGateway implements AssistantGateway {
  const UnavailableGateway();

  ApiException get _error => ApiException(
        code: 'assistant-not-configured',
        message: 'The assistant service is not configured in this build.',
      );

  @override
  Future<String> conversationId() async => throw _error;

  @override
  Future<List<ChatMessage>> history() async => throw _error;

  @override
  Future<ChatMessage> send(String text) async => throw _error;
}

/// Preview builds only (--dart-define=DEMO_LOGIN=true) and only while no AI
/// address is configured: a local scripted assistant, so the chat can be
/// walked through without the AI developer's service.
///
/// Nothing here talks to a network and nothing here is a model: it is a small
/// keyword script that answers in the same shape as the real assistant (text,
/// actions, emergency flag). Every reply starts with the demo marker so it can
/// never be mistaken for the real assistant's answer.
class DemoAssistantGateway implements AssistantGateway {
  const DemoAssistantGateway();

  /// Prefix on every reply. The screen shows it in the bubble.
  static const String marker = 'بيانات تجريبية — ';

  static const List<String> demoTimes = [
    'الأربعاء ٣٠ ديسمبر — ١٠:١٥ ص — د. منى صالح',
    'الأربعاء ٣٠ ديسمبر — ١١:٠٠ ص — د. منى صالح',
    'الخميس ٣١ ديسمبر — ٠٩:٣٠ ص — د. هشام نور',
  ];

  @override
  Future<String> conversationId() async => 'demo-assistant';

  /// Empty, so the screen shows its quick starters first.
  @override
  Future<List<ChatMessage>> history() async => const [];

  @override
  Future<ChatMessage> send(String text) async => reply(text);

  /// The script itself. Pure and synchronous so it can be tested directly.
  static ChatMessage reply(String text) {
    final q = text.trim().toLowerCase();
    ChatMessage m(String body,
            {String? intent,
            List<AssistantAction> actions = const [],
            bool emergency = false}) =>
        ChatMessage(
          id: 'demo-${DateTime.now().microsecondsSinceEpoch}',
          role: ChatRole.assistant,
          text: '$marker$body',
          createdAt: DateTime.now(),
          intent: intent,
          actions: actions,
          emergency: emergency,
        );

    bool has(List<String> words) => words.any(q.contains);

    // 1. Anything that could be an emergency comes first, before anything else.
    if (has([
      'ألم في الصدر', 'الم في الصدر', 'صدر', 'نفس', 'تنفس', 'نزيف', 'إغماء',
      'اغماء', 'جلطة', 'تشنج', 'chest', 'breath', 'bleed', 'faint'
    ])) {
      return m(
        'الأعراض دي ممكن تكون حالة طارئة. اتصل بالإسعاف ١٢٣ أو روح أقرب طوارئ فورًا، ومتستناش رد من المساعد.',
        intent: 'emergency',
        emergency: true,
        actions: const [
          AssistantAction(
              kind: 'escalate',
              label: 'تحويل لفريق الرعاية',
              payload: {'topic': 'أعراض طارئة'}),
        ],
      );
    }

    // 2. The next visit.
    if (has(['زيارتي', 'موعدي', 'القادم', 'next visit', 'my appointment'])) {
      return m(
        'زيارتك القادمة: الأربعاء ٣٠ ديسمبر، ١٠:١٥ ص، د. منى صالح — كشف، مستشفى فيكتيفا، فرع النخيل. تقدر تلغي أو تغيّر من شاشة مواعيدي.',
        intent: 'next_visit',
        actions: const [
          AssistantAction(
              kind: 'link', label: 'افتح مواعيدي', payload: {'route': 'appointments'}),
        ],
      );
    }

    // 3. Results and records.
    if (has(['نتائج', 'تحليل', 'تحاليلي', 'معمل', 'أشعة', 'result', 'lab', 'x-ray'])) {
      return m(
        'آخر نتيجة عندك: صورة دهون الدم من معمل فيكتيفا، المعادي، ٢٨ نوفمبر. النتائج بتظهر في سجلاتي أول ما مقدم الخدمة يحررها.',
        intent: 'records',
        actions: const [
          AssistantAction(
              kind: 'link', label: 'افتح سجلاتي', payload: {'route': 'records'}),
        ],
      );
    }

    // 4. Booking help.
    if (has(['أحجز', 'احجز', 'حجز', 'موعد جديد', 'book'])) {
      return m(
        'أقدر أساعدك تحجز. أقرب مواعيد متاحة:',
        intent: 'book',
        actions: const [
          AssistantAction(kind: 'slots', label: 'شوف المواعيد المتاحة'),
          AssistantAction(
              kind: 'link', label: 'ابحث عن طبيب', payload: {'route': 'find_care'}),
        ],
      );
    }

    // 5. Times.
    if (has(['متاح', 'فاضي', 'أوقات', 'مواعيد متاحة', 'available', 'slot'])) {
      return m(
        'المواعيد المتاحة الأسبوع ده:',
        intent: 'slots',
        actions: const [
          AssistantAction(
              kind: 'slots',
              label: 'المواعيد المتاحة',
              payload: {'slots': demoTimes}),
        ],
      );
    }

    // 6. Prices.
    if (has(['سعر', 'بكام', 'كام', 'price', 'cost'])) {
      return m(
        'الكشف في العيادات المتاحة بيبدأ من ٤٥٠ جنيه، وتحاليل المعمل من ٣٥٠ جنيه. السعر النهائي بيظهر قبل تأكيد الحجز. لو محتاج تفصيل أكتر أقدر أحوّلك للاستقبال.',
        intent: 'price',
        actions: const [
          AssistantAction(
              kind: 'escalate', label: 'اسأل الاستقبال', payload: {'topic': 'استفسار عن سعر'}),
        ],
      );
    }

    // 7. Greeting.
    if (has(['أهلا', 'اهلا', 'مرحبا', 'السلام', 'شكرا', 'hi', 'hello', 'thanks'])) {
      return m(
        'أهلًا بيك. أقدر أساعدك في مواعيدك، ونتايج تحاليلك، وحجز موعد جديد. اسأل براحتك.',
        intent: 'greeting',
      );
    }

    // 8. Everything else: say so plainly and point to a human.
    return m(
      'السؤال ده مش من حاجة أقدر أجاوب عليها في النسخة التجريبية. الأفضل تسأل طبيب أو فريق الرعاية، وأقدر أحوّلك للاستقبال حالًا.',
      intent: 'fallback',
      actions: const [
        AssistantAction(
            kind: 'escalate',
            label: 'تحويل لفريق الرعاية',
            payload: {'topic': 'سؤال من تطبيق المريض'}),
      ],
    );
  }
}

/// Chooses the gateway for this build. One decision, one place.
AssistantGateway assistantGateway() {
  // A configured AI address always wins: the real service is the real service.
  if (AppConfig.assistantEnabled) return HttpAssistantGateway();
  // Preview builds get the local script instead of the honest "not available".
  if (AppConfig.demoLogin) return const DemoAssistantGateway();
  return const UnavailableGateway();
}
