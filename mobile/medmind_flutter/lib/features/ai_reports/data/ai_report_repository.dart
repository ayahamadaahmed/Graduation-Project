import '../../../core/config/app_config.dart';
import '../../../core/network/api_client.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/state/load_cubit.dart';
import 'ai_report_models.dart';

/// The clinical-notes drafts. The app only fetches, edits and records the
/// doctor's decision: the draft itself is produced by the AI service.
///
/// The routes below are the ones the AI developer still has to confirm, so
/// they all live on one constant.
const String _p = '/api/v1/ai-reports'; // TODO(ai-developer): confirm the real base path.

class AiReportRepository {
  AiReportRepository(this._api);

  final ApiClient _api;

  Future<Result<List<AiReport>>> list({String status = 'draft'}) async {
    try {
      final r = await _api.dio.get(_p, queryParameters: {'status': status, 'mine': true});
      final raw = r.data is Map ? (r.data as Map)['items'] : r.data;
      final items = ((raw as List?) ?? const [])
          .map((e) => AiReport.fromJson(Map<String, dynamic>.from(e as Map)))
          .toList();
      if (items.isEmpty && AppConfig.useDemoData) return Result(_demo, demo: true);
      return Result(items);
    } catch (e) {
      if (AppConfig.useDemoData) return Result(_demo, demo: true);
      throw _map(e);
    }
  }

  Future<AiReport> get(String id) async {
    if (id.startsWith('demo-')) {
      return _demo.firstWhere((d) => d.id == id, orElse: () => _demo.first);
    }
    final r = await _api.dio.get('$_p/$id');
    return AiReport.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<AiReport> saveSoap(String id, Soap soap, int version) async {
    if (id.startsWith('demo-')) {
      final base = await get(id);
      return base.copyWith(soap: soap, version: version + 1);
    }
    final r = await _api.dio.put('$_p/$id/soap', data: {
      'soap': soap.toJson(),
      'version': version,
    });
    return AiReport.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<void> approve(String id, Map<String, bool> checklist, String? notes) async {
    if (id.startsWith('demo-')) return;
    await _api.dio.post('$_p/$id/approve', data: {
      'checklist': checklist,
      'note': notes,
    });
  }

  Future<void> reject(String id, String reason) async {
    if (id.startsWith('demo-')) return;
    await _api.dio.post('$_p/$id/reject', data: {'reason': reason});
  }

  ApiException _map(Object e) {
    final ex = ApiException.from(e);
    final sc = ex.statusCode ?? 0;
    if (sc == 404 || sc == 501 || sc == 503) {
      return ApiException(code: 'ai-reports-not-enabled', message: ex.message, statusCode: sc);
    }
    return ex;
  }

  static final List<AiReport> _demo = [
    AiReport(
      id: 'demo-ai-1',
      encounterId: 'ENC-2041',
      patientId: 'demo-p1',
      patientName: 'منى عبد الرحمن',
      status: AiReportStatus.draft,
      confidence: .82,
      modelVersion: 'notes-0.4',
      warnings: ['لم تُسجَّل حساسية دوائية في هذا اللقاء.', 'ضغط الدم مسجَّل مرة واحدة فقط.'],
      soap: const Soap(
        subjective:
            'المريضة تشكو من صداع متكرر من أسبوعين، يزيد آخر النهار، بدون قيء أو زغللة.',
        objective: 'ضغط 130/85، نبض 78، حرارة 36.8، لا علامات عصبية بؤرية.',
        assessment: 'صداع توتري محتمل. لا علامات إنذار حالياً.',
        plan: 'مسكّن عند اللزوم، تقليل الكافيين، متابعة بعد أسبوعين، وإحالة للعصبية لو زاد الألم.',
      ),
    ),
    AiReport(
      id: 'demo-ai-2',
      encounterId: 'ENC-2038',
      patientId: 'demo-p2',
      patientName: 'أحمد سيد',
      status: AiReportStatus.draft,
      confidence: .64,
      modelVersion: 'notes-0.4',
      warnings: ['النتائج المخبرية المذكورة غير مرفقة باللقاء.'],
      soap: const Soap(
        subjective: 'عطش وتبوّل متكرر من 3 أسابيع مع نقص وزن بسيط.',
        objective: 'سكر عشوائي 214، BMI 27.4.',
        assessment: 'اشتباه سكري من النوع الثاني، يحتاج تأكيد معملي.',
        plan: 'HbA1c وصيام سكر، إحالة تغذية، متابعة بعد أسبوع.',
      ),
    ),
  ];
}
