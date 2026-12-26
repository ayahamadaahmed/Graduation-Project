import '../../../core/config/app_config.dart';
import '../../../core/network/api_client.dart';
import '../../../core/state/load_cubit.dart';
import '../../../core/util/fmt.dart';
import 'discovery_demo.dart';
import 'discovery_models.dart';

/// Real: /search/providers, /search/doctors, /search/availability,
/// /public/providers, /public/providers/{id}/branches (no login needed).
/// Demo (labelled): departments, specialties, services and lab tests (tenant
/// routes, GAP-03/06), branch contact and hours (GAP-05), and any list whose
/// real call fails while AppConfig.useDemoData is on.
class DiscoveryRepository {
  DiscoveryRepository(this._api);
  final ApiClient _api;

  static const _p = '/api/v1';

  Future<List<Map<String, dynamic>>> _list(String path, Map<String, dynamic> q) async {
    q.removeWhere((k, v) => v == null || (v is String && v.isEmpty));
    final r = await _api.dio.get(path, queryParameters: q);
    return (r.data as List).map((e) => Map<String, dynamic>.from(e as Map)).toList();
  }

  /// Real first. On error use demo (when enabled). On an empty answer use
  /// demo only when [emptyFallback] (unfiltered lists).
  Future<Result<List<X>>> _with<X>(Future<List<X>> Function() real, List<X> Function() demo, {bool emptyFallback = false}) async {
    try {
      final r = await real();
      if (r.isEmpty && emptyFallback && AppConfig.useDemoData) return Result(demo(), demo: true);
      return Result(r);
    } catch (e) {
      if (AppConfig.useDemoData) return Result(demo(), demo: true);
      rethrow;
    }
  }

  Future<Result<List<Doctor>>> searchDoctors({String? q, String? orgType, String? governorate, String? specialtyCode, String? providerId, String? branchId, int limit = 50}) {
    final noFilter = [q, orgType, governorate, specialtyCode, providerId, branchId].every((e) => e == null || e.isEmpty);
    return _with(
      () async => (await _list('$_p/search/doctors', {
        'q': q, 'org_type': orgType, 'governorate': governorate, 'specialty_code': specialtyCode,
        'provider_id': providerId, 'branch_id': branchId, 'limit': limit,
      })).map(Doctor.fromJson).toList(),
      () => DiscoveryDemo.doctors.where((d) {
        if (providerId != null && d.providerId != providerId) return false;
        if (orgType != null && d.orgType != orgType) return false;
        if (specialtyCode != null && d.specialtyCode != specialtyCode) return false;
        if (branchId != null && DiscoveryDemo.branchOfDoctor(d.id) != branchId) return false;
        if (q != null && q.trim().isNotEmpty) {
          final n = q.trim().toLowerCase();
          return '${d.nameAr} ${d.nameEn} ${d.specialtyAr} ${d.specialtyEn}'.toLowerCase().contains(n);
        }
        return true;
      }).toList(),
      emptyFallback: noFilter,
    );
  }

  Future<Result<List<Provider>>> searchProviders({String? q, String? orgType, String? governorate, String? specialtyCode, int limit = 50}) {
    final noFilter = [q, orgType, governorate, specialtyCode].every((e) => e == null || e.isEmpty);
    return _with(
      () async => (await _list('$_p/search/providers', {'q': q, 'org_type': orgType, 'governorate': governorate, 'specialty_code': specialtyCode, 'limit': limit})).map(Provider.fromJson).toList(),
      () => DiscoveryDemo.providers.where((p) {
        if (orgType != null && p.orgType != orgType) return false;
        if (q != null && q.trim().isNotEmpty) return p.name.toLowerCase().contains(q.trim().toLowerCase());
        return true;
      }).toList(),
      emptyFallback: noFilter,
    );
  }

  Future<Result<List<Provider>>> publicProviders({String? orgType}) => _with(
        () async => (await _list('$_p/public/providers', {'org_type': orgType})).map(Provider.fromJson).toList(),
        () => DiscoveryDemo.providers.where((p) => orgType == null || p.orgType == orgType).toList(),
        emptyFallback: true,
      );

  Future<Result<List<Branch>>> branches(String providerId) {
    if (providerId.startsWith('demo-')) return Future.value(Result(DiscoveryDemo.branchesOf(providerId), demo: true));
    return _with(
      () async => (await _list('$_p/public/providers/$providerId/branches', {})).map(Branch.fromJson).toList(),
      () => DiscoveryDemo.branches,
    );
  }

  Future<Result<List<Slot>>> availability({required DateTime from, DateTime? to, String? timeFrom, String? timeTo, String? providerId, String? orgType, String? branchId, String? governorate, String? doctorId, String? specialtyCode, int limit = 300}) {
    if ((doctorId?.startsWith('demo-') ?? false) || (branchId?.startsWith('demo-') ?? false) || (providerId?.startsWith('demo-') ?? false)) {
      return Future.value(Result(_filterTime(DiscoveryDemo.slots(doctorId: doctorId, branchId: branchId, providerId: providerId, orgType: orgType), timeFrom, timeTo), demo: true));
    }
    return _with(
      () async => (await _list('$_p/search/availability', {
        'date_from': Fmt.iso(from), 'date_to': to == null ? null : Fmt.iso(to),
        'time_from': timeFrom, 'time_to': timeTo, 'provider_id': providerId, 'org_type': orgType,
        'branch_id': branchId, 'governorate': governorate, 'doctor_id': doctorId, 'specialty_code': specialtyCode, 'limit': limit,
      })).map(Slot.fromJson).toList(),
      () => _filterTime(DiscoveryDemo.slots(doctorId: doctorId, branchId: branchId, providerId: providerId, orgType: orgType), timeFrom, timeTo),
      emptyFallback: doctorId == null && branchId == null && providerId == null,
    );
  }

  List<Slot> _filterTime(List<Slot> s, String? from, String? to) => s.where((e) => (from == null || e.start.compareTo(from) >= 0) && (to == null || e.start.compareTo(to) < 0)).toList();

  // Demo-only (no patient-accessible endpoint yet).
  Future<Result<List<Department>>> departments(String providerId) async => const Result(DiscoveryDemo.departments, demo: true);
  Future<Result<List<ServiceItem>>> doctorServices(String doctorId) async => const Result(DiscoveryDemo.services, demo: true);
  Future<Result<List<LabTest>>> labTests(String providerId) async => const Result(DiscoveryDemo.labTests, demo: true);
  List<Specialty> popularSpecialties() => DiscoveryDemo.popularSpecialties;
}
