import '../../../core/config/app_config.dart';
import '../../../core/network/api_client.dart';
import '../../../core/network/api_exception.dart';
import '../../../core/state/load_cubit.dart';
import 'teleconsult_models.dart';

/// Teleconsult sessions.
///
/// The room token is minted by OUR backend, never by the app: the app only
/// asks for it and joins with what it gets back. If the backend does not
/// serve these routes yet (404/501/503) the screens show an honest
/// "video not enabled" state instead of opening a fake room.
///
/// TODO(ai-developer): confirm the final route names with the team. They are
/// all in this file so repointing is a one-line change.
class TeleconsultRepository {
  TeleconsultRepository(this._api);

  final ApiClient _api;
  static const _p = '/api/v1/teleconsult/sessions';

  /// Online visits for the hub. There is no confirmed staff/patient route for
  /// this list yet, so it falls back to labelled demo visits only when
  /// [AppConfig.useDemoData] is on.
  Future<Result<List<TeleconsultVisit>>> visits() async {
    try {
      final r = await _api.dio.get(_p, queryParameters: {'mode': 'online'});
      final raw = r.data is Map ? (r.data as Map)['items'] : r.data;
      final items = ((raw as List?) ?? const [])
          .map((e) => TeleconsultVisit.fromJson(Map<String, dynamic>.from(e as Map)))
          .toList();
      if (items.isEmpty && AppConfig.useDemoData) return Result(_demo, demo: true);
      return Result(items);
    } catch (e) {
      if (AppConfig.useDemoData) return Result(_demo, demo: true);
      throw _map(e);
    }
  }

  /// POST /sessions/{appointment_id}/token -> {livekit_url, room_name, token}
  Future<TeleconsultAccess> token(String appointmentId) async {
    try {
      final r = await _api.dio.post('$_p/$appointmentId/token');
      final data = r.data is Map ? Map<String, dynamic>.from(r.data as Map) : <String, dynamic>{};
      var access = TeleconsultAccess.fromJson(data);
      if (access.livekitUrl.isEmpty && AppConfig.livekitUrlFallback.isNotEmpty) {
        access = access.withUrl(AppConfig.livekitUrlFallback);
      }
      if (!access.isUsable) {
        throw ApiException(
          code: 'video-not-enabled',
          message: 'The server answered but did not return a room.',
        );
      }
      return access;
    } catch (e) {
      throw _map(e);
    }
  }

  /// GET the same route: the consent state as the other side sees it.
  Future<ConsentStatus> consentStatus(String appointmentId) async {
    try {
      final r = await _api.dio.get('$_p/$appointmentId/consent');
      final data = r.data is Map ? Map<String, dynamic>.from(r.data as Map) : <String, dynamic>{};
      return ConsentStatus.fromWire(data['consent'] ?? data['status']);
    } catch (e) {
      throw _map(e);
    }
  }

  /// POST the patient's decision. The doctor can only read it.
  Future<void> setConsent(String appointmentId, bool accepted) async {
    try {
      await _api.dio.post('$_p/$appointmentId/consent', data: {
        'consent': accepted ? 'accepted' : 'declined',
      });
    } catch (e) {
      throw _map(e);
    }
  }

  /// POST the visit end (doctor only).
  Future<void> end(String appointmentId, int seconds) async {
    try {
      await _api.dio.post('$_p/$appointmentId/end', data: {
        'duration_seconds': seconds,
      });
    } catch (e) {
      throw _map(e);
    }
  }

  ApiException _map(Object e) {
    final ex = ApiException.from(e);
    final sc = ex.statusCode ?? 0;
    if (sc == 404 || sc == 501 || sc == 503) {
      return ApiException(code: 'video-not-enabled', message: ex.message, statusCode: sc);
    }
    if (sc == 409) {
      return ApiException(code: 'video-not-confirmed', message: ex.message, statusCode: sc);
    }
    return ex;
  }

  static final List<TeleconsultVisit> _demo = [
    TeleconsultVisit(
      appointmentId: 'demo-online-1',
      counterpart: 'د. هالة منصور',
      date: DateTime.now(),
      start: '18:30',
      branchAr: 'عيادة فيكتيفا — المهندسين',
      branchEn: 'Victiva Clinic — Mohandessin',
      reasonAr: 'متابعة ضغط الدم',
      reasonEn: 'Blood pressure follow-up',
    ),
    TeleconsultVisit(
      appointmentId: 'demo-online-2',
      counterpart: 'د. هالة منصور',
      date: DateTime.now().add(const Duration(days: 3)),
      start: '20:00',
      branchAr: 'عيادة فيكتيفا — المهندسين',
      branchEn: 'Victiva Clinic — Mohandessin',
      reasonAr: 'مراجعة نتائج التحاليل',
      reasonEn: 'Review of lab results',
      consent: ConsentStatus.accepted,
    ),
    TeleconsultVisit(
      appointmentId: 'demo-online-3',
      counterpart: 'د. هالة منصور',
      date: DateTime.now().subtract(const Duration(days: 12)),
      start: '19:00',
      branchAr: 'عيادة فيكتيفا — المهندسين',
      branchEn: 'Victiva Clinic — Mohandessin',
      reasonAr: 'استشارة أولى',
      reasonEn: 'First consultation',
      past: true,
      ended: true,
      consent: ConsentStatus.accepted,
    ),
  ];
}
