import 'package:equatable/equatable.dart';

/// The four SOAP sections, kept as one editable object.
class Soap extends Equatable {
  const Soap({
    this.subjective = '',
    this.objective = '',
    this.assessment = '',
    this.plan = '',
  });

  final String subjective;
  final String objective;
  final String assessment;
  final String plan;

  Soap copyWith({String? subjective, String? objective, String? assessment, String? plan}) => Soap(
        subjective: subjective ?? this.subjective,
        objective: objective ?? this.objective,
        assessment: assessment ?? this.assessment,
        plan: plan ?? this.plan,
      );

  factory Soap.fromJson(Map<String, dynamic> j) {
    Map<String, dynamic> pick(Object? v) =>
        v is Map ? Map<String, dynamic>.from(v) : <String, dynamic>{};
    final s = pick(j['subjective'] ?? j['S'] ?? j['soap']);
    final o = pick(j['objective'] ?? j['O']);
    final a = pick(j['assessment'] ?? j['A']);
    final p = pick(j['plan'] ?? j['P']);
    String text(Object? v) => v == null ? '' : v.toString();
    return Soap(
      subjective: text(j['subjective'] is Map ? s['text'] : j['subjective']),
      objective: text(j['objective'] is Map ? o['text'] : j['objective']),
      assessment: text(j['assessment'] is Map ? a['text'] : j['assessment']),
      plan: text(j['plan'] is Map ? p['text'] : j['plan']),
    );
  }

  Map<String, dynamic> toJson() => {
        'subjective': subjective,
        'objective': objective,
        'assessment': assessment,
        'plan': plan,
      };

  bool get isEmpty => subjective.isEmpty && objective.isEmpty && assessment.isEmpty && plan.isEmpty;

  @override
  List<Object?> get props => [subjective, objective, assessment, plan];
}

enum AiReportStatus { draft, approved, rejected }

AiReportStatus _status(Object? v) {
  switch (v?.toString()) {
    case 'approved':
      return AiReportStatus.approved;
    case 'rejected':
      return AiReportStatus.rejected;
    default:
      return AiReportStatus.draft;
  }
}

/// A draft the clinical-notes agent produced. It is NOT part of the patient's
/// record until a doctor approves it.
class AiReport extends Equatable {
  const AiReport({
    required this.id,
    required this.encounterId,
    required this.patientId,
    required this.patientName,
    required this.status,
    required this.soap,
    this.confidence,
    this.warnings = const [],
    this.modelVersion,
    this.history = const [],
    this.rejectionReason,
    this.signedAt,
    this.version = 1,
  });

  final String id;
  final String encounterId;
  final String patientId;
  final String patientName;
  final AiReportStatus status;
  final Soap soap;
  final double? confidence;
  final List<String> warnings;
  final String? modelVersion;
  final List<String> history;
  final String? rejectionReason;
  final DateTime? signedAt;
  final int version;

  bool get isDraft => status == AiReportStatus.draft;

  factory AiReport.fromJson(Map<String, dynamic> j) => AiReport(
        id: (j['id'] ?? '').toString(),
        encounterId: (j['encounter_id'] ?? j['encounterId'] ?? '').toString(),
        patientId: (j['patient_id'] ?? j['patientId'] ?? '').toString(),
        patientName: (j['patient_name'] ?? j['patientName'] ?? '').toString(),
        status: _status(j['status']),
        soap: Soap.fromJson(j['soap'] is Map ? Map<String, dynamic>.from(j['soap'] as Map) : j),
        confidence: (j['confidence'] is num) ? (j['confidence'] as num).toDouble() : null,
        warnings: ((j['warnings'] as List?) ?? const []).map((e) => e.toString()).toList(),
        modelVersion: j['model_version']?.toString(),
        history: ((j['history'] as List?) ?? const []).map((e) => e.toString()).toList(),
        rejectionReason: j['rejection_reason']?.toString(),
        signedAt: DateTime.tryParse((j['signed_at'] ?? '').toString()),
        version: (j['version'] is num) ? (j['version'] as num).toInt() : 1,
      );

  AiReport copyWith({
    AiReportStatus? status,
    Soap? soap,
    String? rejectionReason,
    DateTime? signedAt,
    int? version,
  }) =>
      AiReport(
        id: id,
        encounterId: encounterId,
        patientId: patientId,
        patientName: patientName,
        status: status ?? this.status,
        soap: soap ?? this.soap,
        confidence: confidence,
        warnings: warnings,
        modelVersion: modelVersion,
        history: history,
        rejectionReason: rejectionReason ?? this.rejectionReason,
        signedAt: signedAt ?? this.signedAt,
        version: version ?? this.version,
      );

  @override
  List<Object?> get props => [id, status, soap, version, rejectionReason];
}
