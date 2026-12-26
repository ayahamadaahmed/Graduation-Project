String _s(Object? v) => v?.toString() ?? '';
String? _n(Object? v) {
  if (v == null) return null;
  final s = v.toString();
  return (s.isEmpty || s == 'null') ? null : s;
}

double? _d(Object? v) => v == null ? null : double.tryParse(v.toString());

/// A patient as the staff directory or the national-ID lookup returns them.
class PatientRef {
  const PatientRef({
    required this.id,
    required this.code,
    required this.name,
    this.maskedNationalId,
    this.phone,
  });

  final String id;
  final String code;
  final String name;
  final String? maskedNationalId;
  final String? phone;

  factory PatientRef.fromJson(Map<String, dynamic> m) => PatientRef(
        id: _s(m['patient_id']),
        code: _s(m['patient_code']),
        name: _s(m['display_name']),
        maskedNationalId: _n(m['masked_national_id']),
        phone: _n(m['phone']),
      );
}

class ConditionItem {
  const ConditionItem({
    required this.name,
    this.icd10,
    required this.status,
    this.severity,
    this.onsetDate,
    this.notes,
  });

  final String name;
  final String? icd10;
  final String status;
  final String? severity;
  final String? onsetDate;
  final String? notes;

  factory ConditionItem.fromJson(Map<String, dynamic> m) => ConditionItem(
        name: _s(m['condition_name']),
        icd10: _n(m['icd10_code']),
        status: _s(m['clinical_status']),
        severity: _n(m['severity']),
        onsetDate: _n(m['onset_date']),
        notes: _n(m['notes']),
      );
}

class AllergyItem {
  const AllergyItem({
    required this.allergen,
    required this.type,
    this.reaction,
    required this.severity,
    required this.status,
  });

  final String allergen;
  final String type;
  final String? reaction;
  final String severity;
  final String status;

  factory AllergyItem.fromJson(Map<String, dynamic> m) => AllergyItem(
        allergen: _s(m['allergen']),
        type: _s(m['allergen_type']),
        reaction: _n(m['reaction']),
        severity: _s(m['severity']),
        status: _s(m['status']),
      );
}

class MedicationItem {
  const MedicationItem({
    required this.name,
    this.dosage,
    this.frequency,
    this.route,
    this.startDate,
    this.endDate,
    required this.status,
  });

  final String name;
  final String? dosage;
  final String? frequency;
  final String? route;
  final String? startDate;
  final String? endDate;
  final String status;

  factory MedicationItem.fromJson(Map<String, dynamic> m) => MedicationItem(
        name: _s(m['medication_name']),
        dosage: _n(m['dosage']),
        frequency: _n(m['frequency']),
        route: _n(m['route']),
        startDate: _n(m['start_date']),
        endDate: _n(m['end_date']),
        status: _s(m['status']),
      );
}

class MedicalHistory {
  const MedicalHistory({
    required this.patientId,
    this.conditions = const [],
    this.allergies = const [],
    this.medications = const [],
  });

  final String patientId;
  final List<ConditionItem> conditions;
  final List<AllergyItem> allergies;
  final List<MedicationItem> medications;

  factory MedicalHistory.fromJson(Map<String, dynamic> m) => MedicalHistory(
        patientId: _s(m['patient_id']),
        conditions: _list(m['conditions'], ConditionItem.fromJson),
        allergies: _list(m['allergies'], AllergyItem.fromJson),
        medications: _list(m['medications'], MedicationItem.fromJson),
      );
}

List<T> _list<T>(Object? raw, T Function(Map<String, dynamic>) build) {
  if (raw is! List) return const [];
  return raw
      .whereType<Map>()
      .map((e) => build(Map<String, dynamic>.from(e)))
      .toList();
}

class VisitItem {
  const VisitItem({
    required this.encounterId,
    required this.type,
    required this.status,
    required this.startedAt,
    this.endedAt,
    this.doctorAr,
    this.doctorEn,
    this.branchAr,
    this.branchEn,
    this.appointmentId,
  });

  final String encounterId;
  final String type;
  final String status;
  final String startedAt;
  final String? endedAt;
  final String? doctorAr, doctorEn, branchAr, branchEn, appointmentId;

  String? doctor(bool ar) => ar ? (doctorAr ?? doctorEn) : (doctorEn ?? doctorAr);
  String? branch(bool ar) => ar ? (branchAr ?? branchEn) : (branchEn ?? branchAr);

  factory VisitItem.fromJson(Map<String, dynamic> m) => VisitItem(
        encounterId: _s(m['encounter_id']),
        type: _s(m['encounter_type']),
        status: _s(m['status']),
        startedAt: _s(m['started_at']),
        endedAt: _n(m['ended_at']),
        doctorAr: _n(m['doctor_name_ar']),
        doctorEn: _n(m['doctor_name_en']),
        branchAr: _n(m['branch_name_ar']),
        branchEn: _n(m['branch_name_en']),
        appointmentId: _n(m['appointment_id']),
      );
}

class ReportSummary {
  const ReportSummary({
    required this.id,
    required this.type,
    required this.status,
    required this.createdAt,
    this.category,
    this.encounterId,
  });

  final String id;
  final String type;
  final String status;
  final String createdAt;
  final String? category;
  final String? encounterId;

  factory ReportSummary.fromJson(Map<String, dynamic> m) => ReportSummary(
        id: _s(m['report_id']),
        type: _s(m['report_type']),
        status: _s(m['status']),
        createdAt: _s(m['created_at']),
        category: _n(m['category']),
        encounterId: _n(m['encounter_id']),
      );
}

class LabResultItem {
  const LabResultItem({
    required this.name,
    this.panel,
    this.value,
    this.unit,
    this.referenceText,
    required this.flag,
    required this.mappingStatus,
  });

  final String name;
  final String? panel;
  final double? value;
  final String? unit;
  final String? referenceText;
  final String flag;
  final String mappingStatus;

  factory LabResultItem.fromJson(Map<String, dynamic> m) => LabResultItem(
        name: _s(m['canonical_name']).isEmpty
            ? _s(m['raw_name'])
            : _s(m['canonical_name']),
        panel: _n(m['panel']),
        value: _d(m['value']),
        unit: _n(m['unit']),
        referenceText: _n(m['reference_text']),
        flag: _s(m['flag']),
        mappingStatus: _s(m['mapping_status']),
      );
}

class LabReportDetail {
  const LabReportDetail({
    required this.reportId,
    required this.status,
    required this.createdAt,
    this.unreadable = const [],
    this.results = const [],
  });

  final String reportId;
  final String status;
  final String createdAt;
  final List<String> unreadable;
  final List<LabResultItem> results;

  factory LabReportDetail.fromJson(Map<String, dynamic> m) => LabReportDetail(
        reportId: _s(m['report_id']),
        status: _s(m['status']),
        createdAt: _s(m['created_at']),
        unreadable: (m['unreadable_fields'] is List)
            ? (m['unreadable_fields'] as List).map((e) => e.toString()).toList()
            : const [],
        results: _list(m['results'], LabResultItem.fromJson),
      );
}

class ClinicalNote {
  const ClinicalNote({
    required this.noteId,
    required this.encounterId,
    required this.type,
    required this.text,
    required this.status,
    required this.createdAt,
    this.title,
    this.doctorAr,
    this.doctorEn,
    this.signedAt,
  });

  final String noteId;
  final String encounterId;
  final String type;
  final String text;
  final String status;
  final String createdAt;
  final String? title;
  final String? doctorAr, doctorEn;
  final String? signedAt;

  bool get isSigned => signedAt != null || status == 'signed' || status == 'released';
  String? doctor(bool ar) => ar ? (doctorAr ?? doctorEn) : (doctorEn ?? doctorAr);

  factory ClinicalNote.fromJson(Map<String, dynamic> m) => ClinicalNote(
        noteId: _s(m['note_id']),
        encounterId: _s(m['encounter_id']),
        type: _s(m['note_type']),
        text: _s(m['note_text']),
        status: _s(m['status']),
        createdAt: _s(m['created_at']),
        title: _n(m['title']),
        doctorAr: _n(m['doctor_name_ar']),
        doctorEn: _n(m['doctor_name_en']),
        signedAt: _n(m['signed_at']),
      );
}

class EncounterInfo {
  const EncounterInfo({
    required this.id,
    required this.patientId,
    required this.type,
    required this.status,
    required this.startedAt,
    this.appointmentId,
    this.doctorId,
  });

  final String id;
  final String patientId;
  final String type;
  final String status;
  final String startedAt;
  final String? appointmentId;
  final String? doctorId;

  factory EncounterInfo.fromJson(Map<String, dynamic> m) => EncounterInfo(
        id: _s(m['id']),
        patientId: _s(m['patient_id']),
        type: _s(m['encounter_type']),
        status: _s(m['status']),
        startedAt: _s(m['started_at']),
        appointmentId: _n(m['appointment_id']),
        doctorId: _n(m['doctor_id']),
      );
}

class ReferralItem {
  const ReferralItem({
    required this.id,
    required this.serviceRequestId,
    required this.destinationProviderId,
    required this.status,
    required this.createdAt,
    this.authorizationReference,
    this.acceptedAt,
  });

  final String id;
  final String serviceRequestId;
  final String destinationProviderId;
  final String status;
  final String createdAt;
  final String? authorizationReference;
  final String? acceptedAt;

  factory ReferralItem.fromJson(Map<String, dynamic> m) => ReferralItem(
        id: _s(m['id']),
        serviceRequestId: _s(m['service_request_id']),
        destinationProviderId: _s(m['destination_provider_id']),
        status: _s(m['status']),
        createdAt: _s(m['created_at']),
        authorizationReference: _n(m['authorization_reference']),
        acceptedAt: _n(m['accepted_at']),
      );
}

class BreakGlassInfo {
  const BreakGlassInfo({
    required this.id,
    required this.scope,
    required this.reasonCode,
    required this.startedAt,
    required this.expiresAt,
    required this.reviewStatus,
    this.patientId,
    this.endedAt,
  });

  final String id;
  final String scope;
  final String reasonCode;
  final String startedAt;
  final String expiresAt;
  final String reviewStatus;
  final String? patientId;
  final String? endedAt;

  bool get isActive => endedAt == null;

  factory BreakGlassInfo.fromJson(Map<String, dynamic> m) => BreakGlassInfo(
        id: _s(m['id']),
        scope: _s(m['scope']),
        reasonCode: _s(m['reason_code']),
        startedAt: _s(m['started_at']),
        expiresAt: _s(m['expires_at']),
        reviewStatus: _s(m['review_status']),
        patientId: _n(m['patient_id']),
        endedAt: _n(m['ended_at']),
      );
}

class StaffAppointment {
  const StaffAppointment({
    required this.id,
    required this.reference,
    required this.patientId,
    required this.patientName,
    required this.status,
    required this.date,
    required this.start,
    required this.end,
    this.phone,
    this.doctorName,
    this.serviceName,
    this.specialtyName,
    this.branchName,
    this.channel,
    this.notes,
  });

  final String id;
  final String reference;
  final String patientId;
  final String patientName;
  final String status;
  final String date;
  final String start;
  final String end;
  final String? phone, doctorName, serviceName, specialtyName, branchName, channel, notes;

  factory StaffAppointment.fromJson(Map<String, dynamic> m) => StaffAppointment(
        id: _s(m['id']),
        reference: _s(m['appointment_reference']),
        patientId: _s(m['patient_id']),
        patientName: _s(m['patient_name']),
        status: _s(m['status']),
        date: _s(m['scheduled_date']),
        start: _s(m['start_time']),
        end: _s(m['end_time']),
        phone: _n(m['phone']),
        doctorName: _n(m['doctor_name']),
        serviceName: _n(m['service_name']),
        specialtyName: _n(m['specialty_name']),
        branchName: _n(m['branch_name']),
        channel: _n(m['channel']),
        notes: _n(m['notes']),
      );
}

class SlotItem {
  const SlotItem({
    required this.id,
    required this.date,
    required this.start,
    required this.end,
    required this.status,
    this.branchAr,
    this.branchEn,
  });

  final String id;
  final String date;
  final String start;
  final String end;
  final String status;
  final String? branchAr, branchEn;

  String? branch(bool ar) => ar ? (branchAr ?? branchEn) : (branchEn ?? branchAr);

  factory SlotItem.fromJson(Map<String, dynamic> m) => SlotItem(
        id: _s(m['id']),
        date: _s(m['slot_date']),
        start: _s(m['start_time']),
        end: _s(m['end_time']),
        status: _s(m['status']),
        branchAr: _n(m['branch_name_ar']),
        branchEn: _n(m['branch_name_en']),
      );
}

class CatalogItem {
  const CatalogItem({
    required this.code,
    required this.category,
    required this.nameAr,
    required this.nameEn,
    this.modality,
  });

  final String code;
  final String category;
  final String nameAr;
  final String nameEn;
  final String? modality;

  String name(bool ar) => ar ? nameAr : nameEn;

  factory CatalogItem.fromJson(Map<String, dynamic> m) => CatalogItem(
        code: _s(m['code']),
        category: _s(m['category']),
        nameAr: _s(m['name_ar']),
        nameEn: _s(m['name_en']),
        modality: _n(m['modality']),
      );
}

/// One row of the doctor's day list. The backend has no staff worklist route
/// yet (GAP-07), so this model is fed by demo data only.
class TodayItem {
  const TodayItem({
    required this.time,
    required this.patientName,
    required this.service,
    required this.status,
    this.reference,
    this.patientId,
  });

  final String time;
  final String patientName;
  final String service;
  final String status;
  final String? reference;
  final String? patientId;
}
