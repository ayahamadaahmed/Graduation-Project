import '../../../core/util/fmt.dart';

/// Laboratory data. Demo only: the backend has no specimen, result-entry or
/// report-release contract for lab staff yet, so this portal runs on the same
/// sample shape the web laboratory workspace uses.
///
/// Three statuses describe three different things and are never merged:
///   1. Appointment status — Pending · Confirmed · Checked In · Completed ·
///      Cancelled. Confirming, moving and checking in a lab booking is the
///      lab front desk's job, not lab staff's.
///   2. Specimen status — Awaiting collection → Collected → In progress →
///      Resulted. Lab staff only.
///   3. Report status — Draft → Under Review → Reviewed → Released. Reviewing
///      and releasing needs a diagnostic reviewer, and the reviewer may not be
///      the person who entered or submitted the result.

enum LabApptStatus { pending, confirmed, checkedIn, completed, cancelled }

String labApptStatusLabel(LabApptStatus s, bool ar) {
  switch (s) {
    case LabApptStatus.pending:
      return ar ? 'معلق' : 'Pending';
    case LabApptStatus.confirmed:
      return ar ? 'مؤكد' : 'Confirmed';
    case LabApptStatus.checkedIn:
      return ar ? 'تم الحضور' : 'Checked In';
    case LabApptStatus.completed:
      return ar ? 'مكتمل' : 'Completed';
    case LabApptStatus.cancelled:
      return ar ? 'ملغي' : 'Cancelled';
  }
}

enum SpecimenStatus { awaiting, collected, inProgress, resulted }

String specimenStatusLabel(SpecimenStatus s, bool ar) {
  switch (s) {
    case SpecimenStatus.awaiting:
      return ar ? 'بانتظار سحب العينة' : 'Awaiting collection';
    case SpecimenStatus.collected:
      return ar ? 'تم سحب العينة' : 'Collected';
    case SpecimenStatus.inProgress:
      return ar ? 'قيد التحليل' : 'In progress';
    case SpecimenStatus.resulted:
      return ar ? 'صدرت النتيجة للمراجعة' : 'Resulted';
  }
}

class SpecimenType {
  const SpecimenType(this.id, this.ar, this.en);
  final String id;
  final String ar;
  final String en;
}

const specimenTypes = <SpecimenType>[
  SpecimenType('blood-edta', 'دم (أنبوب EDTA)', 'Blood (EDTA tube)'),
  SpecimenType('blood-serum', 'دم (مصل)', 'Blood (serum)'),
  SpecimenType('urine', 'بول', 'Urine'),
  SpecimenType('swab', 'مسحة', 'Swab'),
  SpecimenType('other', 'أخرى', 'Other'),
];

String specimenTypeLabel(String? id, bool ar) {
  for (final t in specimenTypes) {
    if (t.id == id) return ar ? t.ar : t.en;
  }
  return '';
}

/// Flags come from the lab's own code list and are shown as issued, never
/// interpreted.
const flagCodes = <String>['', 'N', 'H', 'L', 'A'];

const resultLimits = <String, int>{
  'test': 80,
  'value': 40,
  'unit': 20,
  'range': 40,
  'rows': 30,
  'comment': 500,
};

const int rejectReasonMin = 3;

class SpecimenEvent {
  const SpecimenEvent({required this.status, required this.at, required this.by, this.note});
  final SpecimenStatus status;
  final DateTime at;
  final String by;
  final String? note;
}

class Specimen {
  const Specimen({
    required this.status,
    this.barcode = '',
    this.typeId = '',
    this.collectedAt,
    this.history = const [],
  });

  final SpecimenStatus status;
  final String barcode;
  final String typeId;
  final DateTime? collectedAt;
  final List<SpecimenEvent> history;

  Specimen copyWith({
    SpecimenStatus? status,
    String? barcode,
    String? typeId,
    DateTime? collectedAt,
    List<SpecimenEvent>? history,
  }) =>
      Specimen(
        status: status ?? this.status,
        barcode: barcode ?? this.barcode,
        typeId: typeId ?? this.typeId,
        collectedAt: collectedAt ?? this.collectedAt,
        history: history ?? this.history,
      );
}

class LabBooking {
  const LabBooking({
    required this.id,
    required this.encounter,
    required this.patientId,
    required this.patientName,
    required this.testName,
    required this.branch,
    required this.date,
    required this.time,
    required this.status,
    this.specimen,
  });

  final String id;
  final String encounter;
  final String patientId;
  final String patientName;
  final String testName;
  final String branch;
  final DateTime date;
  final String time;
  final LabApptStatus status;
  final Specimen? specimen;

  SpecimenStatus get specimenStatus => specimen?.status ?? SpecimenStatus.awaiting;

  LabBooking copyWith({LabApptStatus? status, Specimen? specimen}) => LabBooking(
        id: id,
        encounter: encounter,
        patientId: patientId,
        patientName: patientName,
        testName: testName,
        branch: branch,
        date: date,
        time: time,
        status: status ?? this.status,
        specimen: specimen ?? this.specimen,
      );
}

enum LabReportStatus { draft, underReview, reviewed, released }

String labReportStatusLabel(LabReportStatus s, bool ar) {
  switch (s) {
    case LabReportStatus.draft:
      return ar ? 'مسودة' : 'Draft';
    case LabReportStatus.underReview:
      return ar ? 'قيد المراجعة' : 'Under Review';
    case LabReportStatus.reviewed:
      return ar ? 'تمت المراجعة · لم تصدر' : 'Reviewed · not released';
    case LabReportStatus.released:
      return ar ? 'صادرة' : 'Released';
  }
}

/// One analyte row, exactly as the lab issued it. MedMind never fills these in
/// and never interprets them.
class AnalyteRow {
  const AnalyteRow({
    this.test = '',
    this.value = '',
    this.unit = '',
    this.range = '',
    this.flag = '',
  });

  final String test;
  final String value;
  final String unit;
  final String range;
  final String flag;

  bool get isBlank =>
      test.trim().isEmpty &&
      value.trim().isEmpty &&
      unit.trim().isEmpty &&
      range.trim().isEmpty &&
      flag.trim().isEmpty;

  AnalyteRow copyWith({String? test, String? value, String? unit, String? range, String? flag}) =>
      AnalyteRow(
        test: test ?? this.test,
        value: value ?? this.value,
        unit: unit ?? this.unit,
        range: range ?? this.range,
        flag: flag ?? this.flag,
      );
}

/// A validation problem on one row (or on the whole form when [row] is -1).
class RowError {
  const RowError(this.row, this.field, this.code);
  final int row;
  final String field;
  final String code;
}

class LabReportEvent {
  const LabReportEvent({required this.status, required this.at, required this.by, this.note});
  final LabReportStatus status;
  final DateTime at;
  final String by;
  final String? note;
}

class LabResult {
  const LabResult({
    required this.id,
    required this.bookingId,
    required this.patientId,
    required this.patientName,
    required this.testName,
    required this.encounter,
    required this.specimenBarcode,
    required this.date,
    required this.status,
    this.rows = const [],
    this.comment = '',
    this.authorId,
    this.authorName,
    this.submittedById,
    this.submittedByName,
    this.reviewedByName,
    this.releasedByName,
    this.returnedReason,
    this.returnedBy,
    this.history = const [],
  });

  final String id;
  final String bookingId;
  final String patientId;
  final String patientName;
  final String testName;
  final String encounter;
  final String specimenBarcode;
  final DateTime date;
  final LabReportStatus status;
  final List<AnalyteRow> rows;
  final String comment;
  final String? authorId;
  final String? authorName;
  final String? submittedById;
  final String? submittedByName;
  final String? reviewedByName;
  final String? releasedByName;
  final String? returnedReason;
  final String? returnedBy;
  final List<LabReportEvent> history;

  LabResult copyWith({
    LabReportStatus? status,
    List<AnalyteRow>? rows,
    String? comment,
    String? submittedById,
    String? submittedByName,
    String? reviewedByName,
    String? releasedByName,
    String? returnedReason,
    String? returnedBy,
    List<LabReportEvent>? history,
  }) =>
      LabResult(
        id: id,
        bookingId: bookingId,
        patientId: patientId,
        patientName: patientName,
        testName: testName,
        encounter: encounter,
        specimenBarcode: specimenBarcode,
        date: date,
        status: status ?? this.status,
        rows: rows ?? this.rows,
        comment: comment ?? this.comment,
        authorId: authorId,
        authorName: authorName,
        submittedById: submittedById ?? this.submittedById,
        submittedByName: submittedByName ?? this.submittedByName,
        reviewedByName: reviewedByName ?? this.reviewedByName,
        releasedByName: releasedByName ?? this.releasedByName,
        returnedReason: returnedReason ?? this.returnedReason,
        returnedBy: returnedBy ?? this.returnedBy,
        history: history ?? this.history,
      );
}

/// What the laboratory screens read.
class LabSnapshot {
  const LabSnapshot({
    required this.bookings,
    required this.results,
    required this.today,
    required this.userId,
    required this.userName,
    required this.isReviewer,
  });

  final List<LabBooking> bookings;
  final List<LabResult> results;
  final DateTime today;

  /// The signed-in lab user, used for the four-eyes rules. The staff profile
  /// carries no reviewer flag yet, so the demo desk signs in as a reviewer.
  final String userId;
  final String userName;
  final bool isReviewer;

  LabBooking? booking(String id) {
    for (final b in bookings) {
      if (b.id == id) return b;
    }
    return null;
  }

  LabResult? result(String id) {
    for (final r in results) {
      if (r.id == id) return r;
    }
    return null;
  }

  LabResult? activeResultFor(String bookingId) {
    for (final r in results) {
      if (r.bookingId == bookingId) return r;
    }
    return null;
  }

  bool _isToday(DateTime d) => Fmt.iso(d) == Fmt.iso(today);

  int get expectedToday => bookings
      .where((b) => _isToday(b.date) && b.status == LabApptStatus.confirmed)
      .length;

  int get awaitingCollection => bookings
      .where((b) =>
          b.status == LabApptStatus.checkedIn && b.specimenStatus == SpecimenStatus.awaiting)
      .length;

  int get inProgress =>
      bookings
          .where((b) =>
              (b.specimenStatus == SpecimenStatus.collected ||
                  b.specimenStatus == SpecimenStatus.inProgress) &&
              activeResultFor(b.id) == null)
          .length +
      results.where((r) => r.status == LabReportStatus.draft).length;

  int get awaitingReview =>
      results.where((r) => r.status == LabReportStatus.underReview).length;

  int get reviewedNotReleased =>
      results.where((r) => r.status == LabReportStatus.reviewed).length;

  int get released => results.where((r) => r.status == LabReportStatus.released).length;

  int get pendingRequests =>
      bookings.where((b) => b.status == LabApptStatus.pending).length;

  int get confirmedUpcoming => bookings
      .where((b) =>
          b.status == LabApptStatus.confirmed &&
          Fmt.iso(b.date).compareTo(Fmt.iso(today)) >= 0)
      .length;

  /// Bookings in one of the six views the lab works with.
  List<LabBooking> view(String key, {String query = ''}) {
    final needle = query.trim().toLowerCase();
    final rows = bookings.where((b) {
      final sp = b.specimenStatus;
      final upcoming = Fmt.iso(b.date).compareTo(Fmt.iso(today)) >= 0;
      if (key == 'today' && !(_isToday(b.date) && b.status != LabApptStatus.cancelled)) {
        return false;
      }
      if (key == 'arrived' &&
          !(b.status == LabApptStatus.checkedIn && sp == SpecimenStatus.awaiting)) {
        return false;
      }
      if (key == 'collected' &&
          !(sp == SpecimenStatus.collected || sp == SpecimenStatus.inProgress)) {
        return false;
      }
      if (key == 'upcoming' && !(b.status == LabApptStatus.confirmed && upcoming)) {
        return false;
      }
      if (key == 'pending' && !(b.status == LabApptStatus.pending && upcoming)) {
        return false;
      }
      if (needle.isNotEmpty) {
        final hay = [b.id, b.encounter, b.patientId, b.testName, b.specimen?.barcode ?? '']
            .map((e) => e.toLowerCase());
        if (!hay.any((h) => h.contains(needle))) return false;
      }
      return true;
    }).toList();
    rows.sort((a, b) {
      final byDate = Fmt.iso(a.date).compareTo(Fmt.iso(b.date));
      return byDate != 0 ? byDate : a.time.compareTo(b.time);
    });
    return rows;
  }

  /// Which report actions this lab user may take (drives the buttons; the
  /// operations check again).
  List<String> actionsFor(LabResult r) {
    final out = <String>[];
    if (r.status == LabReportStatus.draft) {
      out.addAll(['edit', 'submit']);
    }
    final own = r.authorId == userId || r.submittedById == userId;
    final canReview = isReviewer && !own;
    if (r.status == LabReportStatus.underReview && canReview) {
      out.addAll(['approve', 'reject']);
    }
    if (r.status == LabReportStatus.reviewed && canReview) out.add('release');
    return out;
  }

  bool isOwnWork(LabResult r) => r.authorId == userId || r.submittedById == userId;
}

/// Result of a lab operation.
class LabOutcome {
  const LabOutcome.ok(this.booking, this.report, [this.errors = const []])
      : error = null,
        ok = true;
  const LabOutcome.fail(this.error, {this.errors = const []})
      : booking = null,
        report = null,
        ok = false;

  final bool ok;
  final LabBooking? booking;
  final LabResult? report;
  final String? error;
  final List<RowError> errors;
}
