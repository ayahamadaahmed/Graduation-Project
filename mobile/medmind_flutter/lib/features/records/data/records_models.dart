import '../../../core/util/fmt.dart';

enum RecordKind { lab, imaging, note, visit, other }

String _s(Object? v) => v?.toString() ?? '';

/// The record endpoints return untyped JSON (DOC-3: shapes undocumented), so
/// parsing here is deliberately tolerant: several key spellings are tried and
/// missing fields degrade to empty text instead of crashing.
dynamic _first(Map j, List<String> keys) {
  for (final k in keys) {
    if (j[k] != null) return j[k];
  }
  return null;
}

RecordKind kindOf(String raw) {
  final s = raw.toLowerCase();
  if (s.contains('note')) return RecordKind.note;
  if (s.contains('imag') || s.contains('radio') || s.contains('xray') || s.contains('x-ray')) return RecordKind.imaging;
  if (s.contains('service') || s.contains('visit') || s.contains('encounter')) return RecordKind.visit;
  if (s.contains('lab') || s.contains('report') || s.contains('diagnostic')) return RecordKind.lab;
  return RecordKind.other;
}

class RecordItem {
  const RecordItem({required this.id, required this.kind, required this.title, required this.provider, required this.date, this.amended = false, this.revision, this.reportId, this.raw = const {}});

  factory RecordItem.fromJson(Map<String, dynamic> j) {
    final type = _s(_first(j, ['record_type', 'type', 'kind', 'resource_type', 'entry_type']));
    return RecordItem(
      id: _s(_first(j, ['source_id', 'resource_id', 'id', 'record_id', 'report_id'])),
      kind: kindOf(type.isEmpty ? _s(_first(j, ['report_type', 'category'])) : type),
      title: _s(_first(j, ['title', 'display_title', 'name', 'summary', 'report_name'])),
      provider: _s(_first(j, ['provider_name', 'provider', 'organisation', 'source_name'])),
      date: Fmt.dateTime(_s(_first(j, ['occurred_at', 'released_at', 'issued_at', 'date', 'event_date', 'created_at']))),
      amended: (_first(j, ['amended', 'is_amended']) == true) || ((_first(j, ['revision', 'revision_no']) as num?) ?? 0) > 1,
      revision: (_first(j, ['revision', 'revision_no']) as num?)?.toInt(),
      reportId: _s(_first(j, ['report_id'])).isEmpty ? null : _s(_first(j, ['report_id'])),
      raw: j,
    );
  }

  final String id, title, provider;
  final RecordKind kind;
  final DateTime? date;
  final bool amended;
  final int? revision;
  final String? reportId;
  final Map<String, dynamic> raw;
}

class Analyte {
  const Analyte({required this.name, required this.value, this.unit = '', this.low, this.high, this.flag});
  final String name, value, unit;
  final double? low, high;

  /// Printed lab flag exactly as issued (H, L, ...). Never coloured as
  /// good or bad and never interpreted.
  final String? flag;

  double? get number => double.tryParse(value);
}

class ReportDoc {
  const ReportDoc({required this.id, required this.name, this.mime = '', this.size});
  final String id, name, mime;
  final int? size;
}

class ReportDetail {
  const ReportDetail({required this.id, required this.title, required this.provider, required this.branch, required this.released, this.revision = 1, this.amendReason, this.amendedAt, this.analytes = const [], this.documents = const [], this.text});

  factory ReportDetail.fromJson(Map<String, dynamic> j) {
    final content = j['content'] is Map ? Map<String, dynamic>.from(j['content'] as Map) : <String, dynamic>{};
    final list = (_first(content, ['analytes', 'results', 'observations', 'tests', 'values', 'items']) ?? _first(j, ['analytes', 'results'])) as List?;
    final analytes = <Analyte>[];
    for (final e in list ?? const []) {
      if (e is! Map) continue;
      double? low = (_first(e, ['ref_low', 'low', 'reference_low', 'min']) as num?)?.toDouble();
      double? high = (_first(e, ['ref_high', 'high', 'reference_high', 'max']) as num?)?.toDouble();
      final rr = _s(_first(e, ['reference_range', 'ref_range', 'range', 'ref']));
      if ((low == null || high == null) && rr.isNotEmpty) {
        final m = RegExp(r'(-?\d+(?:\.\d+)?)\s*[-–to]+\s*(-?\d+(?:\.\d+)?)').firstMatch(rr);
        if (m != null) {
          low ??= double.tryParse(m.group(1)!);
          high ??= double.tryParse(m.group(2)!);
        }
      }
      final flag = _s(_first(e, ['flag', 'abnormal_flag', 'lab_flag', 'interpretation_flag']));
      analytes.add(Analyte(
        name: _s(_first(e, ['name', 'analyte', 'test_name', 'display', 'code'])),
        value: _s(_first(e, ['value', 'result', 'result_value'])),
        unit: _s(_first(e, ['unit', 'units'])),
        low: low, high: high, flag: flag.isEmpty ? null : flag,
      ));
    }
    final docsRaw = (_first(j, ['documents', 'medical_documents', 'files']) as List?) ?? const [];
    final rev = (_first(j, ['revision', 'revision_no', 'current_revision']) as num?)?.toInt() ?? 1;
    return ReportDetail(
      id: _s(_first(j, ['id', 'report_id'])),
      title: _s(_first(j, ['title', 'display_title', 'name', 'report_name'])),
      provider: _s(_first(j, ['provider_name', 'provider'])),
      branch: _s(_first(j, ['branch_name', 'branch'])),
      released: Fmt.dateTime(_s(_first(j, ['released_at', 'issued_at', 'created_at']))),
      revision: rev,
      amendReason: _first(j, ['amendment_reason', 'amend_reason', 'revision_reason'])?.toString(),
      amendedAt: Fmt.dateTime(_s(_first(j, ['amended_at', 'revised_at']))),
      analytes: analytes,
      documents: [
        for (final d in docsRaw)
          if (d is Map) ReportDoc(id: _s(_first(d, ['id', 'document_id'])), name: _s(_first(d, ['filename', 'name', 'title'])), mime: _s(_first(d, ['mime_type', 'content_type'])), size: (_first(d, ['size', 'byte_size', 'size_bytes']) as num?)?.toInt()),
      ],
      text: _first(content, ['text', 'body', 'findings', 'impression'])?.toString(),
    );
  }

  final String id, title, provider, branch;
  final DateTime? released, amendedAt;
  final int revision;
  final String? amendReason, text;
  final List<Analyte> analytes;
  final List<ReportDoc> documents;
  bool get amended => revision > 1 || amendReason != null;
}

class NoteDetail {
  const NoteDetail({required this.title, required this.doctor, required this.provider, required this.signed, required this.released, required this.body});
  factory NoteDetail.fromJson(Map<String, dynamic> j) => NoteDetail(
        title: _s(_first(j, ['title', 'subject', 'note_type'])),
        doctor: _s(_first(j, ['doctor_name', 'author_name', 'author'])),
        provider: _s(_first(j, ['provider_name', 'provider'])),
        signed: Fmt.dateTime(_s(_first(j, ['signed_at', 'created_at']))),
        released: Fmt.dateTime(_s(_first(j, ['released_at']))),
        body: _s(_first(j, ['body', 'content', 'text', 'note'])),
      );
  final String title, doctor, provider, body;
  final DateTime? signed, released;
}

class ServiceEvent {
  const ServiceEvent({required this.title, required this.provider, required this.date, required this.type, required this.status, this.related = const []});
  factory ServiceEvent.fromJson(Map<String, dynamic> j) => ServiceEvent(
        title: _s(_first(j, ['title', 'service_name', 'name'])),
        provider: _s(_first(j, ['provider_name', 'provider'])),
        date: Fmt.dateTime(_s(_first(j, ['occurred_at', 'date', 'started_at', 'created_at']))),
        type: _s(_first(j, ['service_type', 'type', 'visit_type'])),
        status: _s(_first(j, ['status'])),
        related: [for (final e in ((_first(j, ['records', 'related', 'items']) as List?) ?? const [])) if (e is Map) RecordItem.fromJson(Map<String, dynamic>.from(e))],
      );
  final String title, provider, type, status;
  final DateTime? date;
  final List<RecordItem> related;
}

class AppNotification {
  const AppNotification({required this.id, required this.title, required this.body, required this.createdAt, required this.read});
  factory AppNotification.fromJson(Map<String, dynamic> j) => AppNotification(
        id: _s(j['id']), title: _s(j['title']), body: _s(j['body']),
        createdAt: Fmt.dateTime(_s(j['created_at'])), read: j['read_at'] != null,
      );
  final String id, title, body;
  final DateTime? createdAt;
  final bool read;
  AppNotification asRead() => AppNotification(id: id, title: title, body: body, createdAt: createdAt, read: true);
}
