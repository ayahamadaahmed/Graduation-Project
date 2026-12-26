import '../../../core/config/app_config.dart';
import '../../../core/network/api_client.dart';
import '../../../core/state/load_cubit.dart';
import 'doctor_demo.dart';
import 'doctor_models.dart';

/// The doctor side of the API. Every route carries X-Tenant-ID (added by the
/// client interceptor from the staff session).
///
/// Real: lookup, directory search, appointment by reference, medical history,
/// visits, reports and lab report detail, clinical notes (list, create, sign),
/// encounters, vitals, diagnoses, medication orders, treatment plans, service
/// catalog, service requests, referrals, break-glass, doctor availability,
/// consultations and SOAP drafts.
///
/// Demo only (labelled, behind DEMO_DATA): the day list (no staff worklist
/// route: GAP-07), the booked list on the schedule (GAP-09) and the inbox.
class DoctorRepository {
  DoctorRepository(this._api);
  final ApiClient _api;

  static const _p = '/api/v1';

  Future<Result<List<T>>> _listWithDemo<T>(
    Future<List<T>> Function() real,
    List<T> Function() demo,
  ) async {
    try {
      return Result(await real());
    } catch (e) {
      if (AppConfig.useDemoData) return Result(demo(), demo: true);
      rethrow;
    }
  }

  static List<Map<String, dynamic>> _maps(Object? raw) {
    if (raw is! List) return const [];
    return raw
        .whereType<Map>()
        .map((e) => Map<String, dynamic>.from(e))
        .toList();
  }

  // ---------------------------------------------------------------- patients
  Future<PatientRef?> lookupByNationalId(String nationalId,
      {required bool arabic}) async {
    final r = await _api.dio.post(
      '$_p/staff/patients/lookup',
      data: {
        'national_id': nationalId.trim(),
        'language': arabic ? 'ar' : 'en',
      },
    );
    final m = Map<String, dynamic>.from(r.data as Map);
    if (m['found'] != true || m['patient'] is! Map) return null;
    return PatientRef.fromJson(Map<String, dynamic>.from(m['patient'] as Map));
  }

  Future<List<PatientRef>> searchPatients(String query) async {
    final r = await _api.dio.get('$_p/patients',
        queryParameters: {'q': query.trim(), 'limit': 20});
    return _maps(r.data).map(PatientRef.fromJson).toList();
  }

  // ------------------------------------------------------------ appointments
  Future<StaffAppointment> appointment(String reference) async {
    final r = await _api.dio
        .get('$_p/appointments/reference/${Uri.encodeComponent(reference)}');
    return StaffAppointment.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<List<StaffAppointment>> patientAppointments(String patientId) async {
    final r = await _api.dio.get('$_p/appointments/patient/$patientId',
        queryParameters: {'limit': 20});
    final m = Map<String, dynamic>.from(r.data as Map);
    return _maps(m['appointments'])
        .map(StaffAppointment.fromJson)
        .toList();
  }

  // ------------------------------------------------------------------- chart
  Future<MedicalHistory> medicalHistory(String patientId) async {
    final r =
        await _api.dio.get('$_p/staff/patients/$patientId/medical-history');
    return MedicalHistory.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<List<VisitItem>> visits(String patientId) async {
    final r = await _api.dio.get('$_p/staff/patients/$patientId/visits',
        queryParameters: {'limit': 30});
    final m = Map<String, dynamic>.from(r.data as Map);
    return _maps(m['items']).map(VisitItem.fromJson).toList();
  }

  Future<List<ReportSummary>> reports(String patientId, {String? type}) async {
    final r = await _api.dio.get('$_p/staff/patients/$patientId/reports',
        queryParameters: {
          if (type != null && type.isNotEmpty) 'report_type': type,
          'limit': 30,
        });
    final m = Map<String, dynamic>.from(r.data as Map);
    return _maps(m['items']).map(ReportSummary.fromJson).toList();
  }

  Future<LabReportDetail> labReport(String patientId, String reportId) async {
    final r = await _api.dio.get(
        '$_p/staff/patients/$patientId/reports/lab/$reportId');
    return LabReportDetail.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  // ------------------------------------------------------------------- notes
  Future<List<ClinicalNote>> notes(String patientId, {String? encounterId}) async {
    final r = await _api.dio.get('$_p/staff/patients/$patientId/clinical-notes',
        queryParameters: {
          if (encounterId != null && encounterId.isNotEmpty)
            'encounter_id': encounterId,
          'limit': 30,
        });
    final m = Map<String, dynamic>.from(r.data as Map);
    return _maps(m['items']).map(ClinicalNote.fromJson).toList();
  }

  Future<ClinicalNote> createNote({
    required String patientId,
    required String encounterId,
    required String noteType,
    required String text,
    String? title,
    bool sign = false,
  }) async {
    final r = await _api.dio
        .post('$_p/staff/patients/$patientId/clinical-notes', data: {
      'encounter_id': encounterId,
      'note_type': noteType,
      'note_text': text,
      if (title != null && title.isNotEmpty) 'title': title,
      'sign': sign,
    });
    return ClinicalNote.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<ClinicalNote> signNote(String patientId, String noteId) async {
    final r = await _api.dio.post(
        '$_p/staff/patients/$patientId/clinical-notes/$noteId/sign');
    return ClinicalNote.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  // -------------------------------------------------------------- encounter
  Future<EncounterInfo> openEncounter({
    required String patientId,
    required String appointmentId,
    String type = 'outpatient',
  }) async {
    final r = await _api.dio.post('$_p/encounters', data: {
      'patient_id': patientId,
      'appointment_id': appointmentId,
      'encounter_type': type,
    });
    return EncounterInfo.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<EncounterInfo> encounter(String encounterId) async {
    final r = await _api.dio.get('$_p/encounters/$encounterId');
    return EncounterInfo.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  // ------------------------------------------- clinical depth: untyped lists
  Future<List<Map<String, dynamic>>> vitals(String patientId) async =>
      _maps((await _api.dio
              .get('$_p/staff/patients/$patientId/vitals'))
          .data);

  Future<Map<String, dynamic>> addVital({
    required String patientId,
    required String encounterId,
    required String observationType,
    required String value,
    required String unit,
  }) async {
    final r = await _api.dio
        .post('$_p/staff/patients/$patientId/vitals', data: {
      'encounter_id': encounterId,
      'observation_type': observationType,
      'value': value,
      'unit': unit,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<List<Map<String, dynamic>>> diagnoses(String patientId) async =>
      _maps((await _api.dio
              .get('$_p/staff/patients/$patientId/diagnoses'))
          .data);

  Future<Map<String, dynamic>> addDiagnosis({
    required String patientId,
    required String encounterId,
    required String code,
    required String description,
    String rank = 'primary',
    String status = 'provisional',
  }) async {
    final r = await _api.dio
        .post('$_p/staff/patients/$patientId/diagnoses', data: {
      'encounter_id': encounterId,
      'code': code,
      'description': description,
      'diagnosis_rank': rank,
      'status': status,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<List<Map<String, dynamic>>> medicationOrders(String patientId) async =>
      _maps((await _api.dio
              .get('$_p/staff/patients/$patientId/medication-orders'))
          .data);

  Future<Map<String, dynamic>> addMedicationOrder({
    required String patientId,
    required String encounterId,
    required String name,
    String? dose,
    String? route,
    String? frequency,
    int? durationDays,
    String? instructions,
  }) async {
    final r = await _api.dio.post(
        '$_p/staff/patients/$patientId/medication-orders',
        data: {
          'encounter_id': encounterId,
          'medication_name': name,
          if (dose != null && dose.isNotEmpty) 'dose': dose,
          if (route != null && route.isNotEmpty) 'route': route,
          if (frequency != null && frequency.isNotEmpty) 'frequency': frequency,
          if (durationDays != null) 'duration_days': durationDays,
          if (instructions != null && instructions.isNotEmpty)
            'instructions': instructions,
        });
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<List<Map<String, dynamic>>> treatmentPlans(String patientId) async =>
      _maps((await _api.dio
              .get('$_p/staff/patients/$patientId/treatment-plans'))
          .data);

  Future<Map<String, dynamic>> addTreatmentPlan({
    required String patientId,
    required String encounterId,
    required String title,
    required String planText,
    String status = 'draft',
  }) async {
    final r = await _api.dio
        .post('$_p/staff/patients/$patientId/treatment-plans', data: {
      'encounter_id': encounterId,
      'title': title,
      'plan_text': planText,
      'status': status,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  // ------------------------------------------------------- orders/referrals
  Future<List<CatalogItem>> serviceCatalog() async {
    final r = await _api.dio.get('$_p/service-catalog');
    return _maps(r.data).map(CatalogItem.fromJson).toList();
  }

  Future<Map<String, dynamic>> createServiceRequest({
    required String patientId,
    required String encounterId,
    required String serviceCode,
    String priority = 'routine',
    String? clinicalQuestion,
  }) async {
    final r = await _api.dio.post('$_p/service-requests', data: {
      'patient_id': patientId,
      'encounter_id': encounterId,
      'service_code': serviceCode,
      'priority': priority,
      if (clinicalQuestion != null && clinicalQuestion.isNotEmpty)
        'clinical_question': clinicalQuestion,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<ReferralItem> createReferral({
    required String serviceRequestId,
    required String destinationProviderId,
  }) async {
    final r = await _api.dio.post('$_p/referrals', data: {
      'service_request_id': serviceRequestId,
      'destination_provider_id': destinationProviderId.trim(),
    });
    return ReferralItem.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<Result<List<ReferralItem>>> referrals({String direction = 'outgoing'}) {
    return _listWithDemo(
      () async {
        final r = await _api.dio.get('$_p/referrals',
            queryParameters: {'direction': direction});
        return _maps(r.data).map(ReferralItem.fromJson).toList();
      },
      () => DoctorDemo.referrals,
    );
  }

  // -------------------------------------------------------------- break glass
  Future<BreakGlassInfo> startBreakGlass({
    required String patientId,
    required String reasonCode,
    required String reasonText,
  }) async {
    final r = await _api.dio.post('$_p/break-glass', data: {
      'patient_id': patientId,
      'reason_code': reasonCode,
      'reason_text': reasonText,
    });
    return BreakGlassInfo.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<BreakGlassInfo> endBreakGlass(String eventId) async {
    final r = await _api.dio.post('$_p/break-glass/$eventId/end');
    return BreakGlassInfo.fromJson(Map<String, dynamic>.from(r.data as Map));
  }

  Future<List<BreakGlassInfo>> breakGlassReviews() async {
    final r = await _api.dio.get('$_p/break-glass/reviews');
    return _maps(r.data).map(BreakGlassInfo.fromJson).toList();
  }

  // --------------------------------------------------------------- schedule
  Future<List<SlotItem>> availability(String doctorId, DateTime from) async {
    final to = from.add(const Duration(days: 7));
    final r = await _api.dio.get('$_p/doctors/$doctorId/availability',
        queryParameters: {
          'date_from': _date(from),
          'date_to': _date(to),
          'limit': 60,
        });
    return _maps(r.data).map(SlotItem.fromJson).toList();
  }

  static String _date(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  // --------------------------------------------------- consultation and SOAP
  Future<Map<String, dynamic>> openConsultation({
    required String patientId,
    required String encounterId,
  }) async {
    final r = await _api.dio.post('$_p/consultations', data: {
      'patient_id': patientId,
      'encounter_id': encounterId,
    });
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<Map<String, dynamic>> generateSoap(String consultationId) async {
    final r = await _api.dio
        .post('$_p/consultations/$consultationId/generate-soap');
    return Map<String, dynamic>.from(r.data as Map);
  }

  Future<Map<String, dynamic>> submitSoap(String draftId) async {
    final r = await _api.dio.post('$_p/soap-drafts/$draftId/submit');
    return Map<String, dynamic>.from(r.data as Map);
  }

  // ------------------------------------------------------------ demo-only
  /// The doctor's day list. No staff worklist route exists (GAP-07).
  Result<List<TodayItem>> today() => Result(DoctorDemo.today,
      demo: AppConfig.useDemoData);

  /// Booked appointments on the schedule. No doctor-scoped list (GAP-09).
  Result<List<String>> bookedSlots() => Result(DoctorDemo.bookedSlots,
      demo: AppConfig.useDemoData);

  /// Staff inbox. /api/v1/notifications exists but its staff scope is not
  /// documented, so this stays demo data.
  Result<List<Map<String, String>>> inbox() => Result(DoctorDemo.inbox,
      demo: AppConfig.useDemoData);
}
