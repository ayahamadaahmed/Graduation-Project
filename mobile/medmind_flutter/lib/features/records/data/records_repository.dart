import '../../../core/config/app_config.dart';
import '../../../core/network/api_client.dart';
import '../../../core/state/load_cubit.dart';
import 'records_demo.dart';
import 'records_models.dart';

/// REAL: GET /patients/me/{timeline,reports,reports/{id},notes/{id},
/// services/{id},notifications}, report document download-url.
/// Demo (labelled, only when AppConfig.useDemoData): used when the call
/// fails or the list is empty, so the screens can be reviewed on an empty
/// test patient.
class RecordsRepository {
  RecordsRepository(this._api);
  final ApiClient _api;
  static const _p = '/api/v1/patients/me';

  Future<Result<List<RecordItem>>> timeline({int limit = 100}) async {
    try {
      final r = await _api.dio.get('$_p/timeline', queryParameters: {'limit': limit});
      final items = ((r.data as Map)['items'] as List? ?? const []).map((e) => RecordItem.fromJson(Map<String, dynamic>.from(e as Map))).toList();
      if (items.isEmpty && AppConfig.useDemoData) return Result(RecordsDemo.timeline, demo: true);
      return Result(items);
    } catch (_) {
      if (AppConfig.useDemoData) return Result(RecordsDemo.timeline, demo: true);
      rethrow;
    }
  }

  Future<Result<List<RecordItem>>> reports() async {
    try {
      final r = await _api.dio.get('$_p/reports');
      final items = (r.data as List).map((e) => RecordItem.fromJson(Map<String, dynamic>.from(e as Map))).toList();
      if (items.isEmpty && AppConfig.useDemoData) return Result(RecordsDemo.reports, demo: true);
      return Result(items);
    } catch (_) {
      if (AppConfig.useDemoData) return Result(RecordsDemo.reports, demo: true);
      rethrow;
    }
  }

  Future<Result<ReportDetail>> report(String id) async {
    if (id.startsWith('demo-')) return Result(RecordsDemo.report(id), demo: true);
    final r = await _api.dio.get('$_p/reports/$id');
    return Result(ReportDetail.fromJson(Map<String, dynamic>.from(r.data as Map)));
  }

  /// Short-lived signed URL; opened outside the app.
  Future<String> documentUrl(String reportId, String documentId) async {
    final r = await _api.dio.get('$_p/reports/$reportId/documents/$documentId/download-url');
    return (r.data as Map)['url'] as String;
  }

  Future<Result<NoteDetail>> note(String id) async {
    if (id.startsWith('demo-')) return const Result(RecordsDemo.note, demo: true);
    final r = await _api.dio.get('$_p/notes/$id');
    return Result(NoteDetail.fromJson(Map<String, dynamic>.from(r.data as Map)));
  }

  Future<Result<ServiceEvent>> service(String id) async {
    if (id.startsWith('demo-')) {
      return Result(ServiceEvent(title: 'زيارة عيادة القلب', provider: 'مستشفى فيكتيفا', date: DateTime(2026, 11, 14), type: 'كشف عيادة', status: 'completed', related: [RecordsDemo.timeline[1], RecordsDemo.timeline[0]]), demo: true);
    }
    final r = await _api.dio.get('$_p/services/$id');
    return Result(ServiceEvent.fromJson(Map<String, dynamic>.from(r.data as Map)));
  }

  Future<Result<List<AppNotification>>> notifications() async {
    try {
      final r = await _api.dio.get('$_p/notifications', queryParameters: {'limit': 50});
      final items = (r.data as List).map((e) => AppNotification.fromJson(Map<String, dynamic>.from(e as Map))).toList();
      if (items.isEmpty && AppConfig.useDemoData) return Result(_demoNotes(), demo: true);
      return Result(items);
    } catch (_) {
      if (AppConfig.useDemoData) return Result(_demoNotes(), demo: true);
      rethrow;
    }
  }

  List<AppNotification> _demoNotes() => [
        AppNotification(id: 'demo-n1', title: 'صدرت نتيجة جديدة', body: 'معمل فيكتيفا', createdAt: DateTime.now().subtract(const Duration(hours: 2)), read: false),
        AppNotification(id: 'demo-n2', title: 'تم توثيق هويتك', body: 'يمكنك الآن رؤية سجلاتك', createdAt: DateTime(2026, 11, 20), read: true),
      ];

  Future<void> markRead(String id) async {
    if (id.startsWith('demo-')) return;
    await _api.dio.post('/api/v1/notifications/$id/read');
  }
}
