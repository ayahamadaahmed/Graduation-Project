import '../../../core/config/app_config.dart';
import '../../../core/state/load_cubit.dart';
import '../../../core/util/fmt.dart';
import 'lab_demo.dart';
import 'lab_models.dart';

/// The laboratory's operations. Demo only: the backend has no specimen,
/// result-entry or release contract yet, so these rules run on the demo state
/// in memory — the same rules the web laboratory workspace applies. A real
/// backend has to enforce them server-side, including the four-eyes rule.
class LabRepository {
  LabRepository() {
    final now = DateTime.now();
    _today = DateTime(now.year, now.month, now.day);
    if (AppConfig.useDemoData) {
      _bookings.addAll(LabDemo.bookings(_today));
      _results.addAll(LabDemo.results(_today));
    }
  }

  late final DateTime _today;
  final List<LabBooking> _bookings = [];
  final List<LabResult> _results = [];
  int _nextReport = 106;

  static final _barcode = RegExp(r'^[A-Za-z0-9-]{4,32}$');
  static final _numericStart = RegExp(r'^[<>≤≥]?\s*-?\d');
  static final _numeric = RegExp(r'^[<>≥≤]?\s*-?\d+(\.\d+)?$');

  DateTime get today => _today;

  Result<LabSnapshot> snapshot() => Result(
        LabSnapshot(
          bookings: List.unmodifiable(_bookings),
          results: List.unmodifiable(_results),
          today: _today,
          userId: LabDemo.userId,
          userName: LabDemo.userName,
          isReviewer: LabDemo.isReviewer,
        ),
        demo: AppConfig.useDemoData,
      );

  LabBooking? _booking(String id) {
    for (final b in _bookings) {
      if (b.id == id) return b;
    }
    return null;
  }

  LabResult? _result(String id) {
    for (final r in _results) {
      if (r.id == id) return r;
    }
    return null;
  }

  LabResult? _activeFor(String bookingId) {
    for (final r in _results) {
      if (r.bookingId == bookingId) return r;
    }
    return null;
  }

  void _saveBooking(LabBooking next) {
    final i = _bookings.indexWhere((b) => b.id == next.id);
    if (i >= 0) _bookings[i] = next;
  }

  void _saveResult(LabResult next) {
    final i = _results.indexWhere((r) => r.id == next.id);
    if (i >= 0) _results[i] = next;
  }

  // --------------------------------------------------------------- specimens

  Future<LabOutcome> collect(String bookingId, {required String barcode, required String type}) async {
    final b = _booking(bookingId);
    if (b == null) return const LabOutcome.fail('not-found');
    if (b.status != LabApptStatus.checkedIn) return const LabOutcome.fail('not-arrived');
    if (b.specimenStatus != SpecimenStatus.awaiting) {
      return const LabOutcome.fail('already-collected');
    }
    final code = barcode.trim();
    if (code.isEmpty) return const LabOutcome.fail('barcode-required');
    if (!_barcode.hasMatch(code)) return const LabOutcome.fail('barcode-format');
    if (!specimenTypes.any((t) => t.id == type)) return const LabOutcome.fail('type-required');
    if (_bookings.any((x) => x.id != b.id && x.specimen?.barcode == code)) {
      return const LabOutcome.fail('barcode-in-use');
    }
    final now = DateTime.now();
    final next = b.copyWith(
      specimen: Specimen(
        status: SpecimenStatus.collected,
        barcode: code,
        typeId: type,
        collectedAt: now,
        history: [
          ...(b.specimen?.history ?? const []),
          SpecimenEvent(
            status: SpecimenStatus.collected,
            at: now,
            by: LabDemo.userName,
            note: '${specimenTypeLabel(type, false)} · barcode $code',
          ),
        ],
      ),
    );
    _saveBooking(next);
    return LabOutcome.ok(next, null);
  }

  Future<LabOutcome> startProcessing(String bookingId) async {
    final b = _booking(bookingId);
    if (b == null) return const LabOutcome.fail('not-found');
    if (b.specimenStatus != SpecimenStatus.collected) {
      return const LabOutcome.fail('not-collected');
    }
    final now = DateTime.now();
    final next = b.copyWith(
      specimen: b.specimen!.copyWith(
        status: SpecimenStatus.inProgress,
        history: [
          ...b.specimen!.history,
          SpecimenEvent(status: SpecimenStatus.inProgress, at: now, by: LabDemo.userName),
        ],
      ),
    );
    _saveBooking(next);
    return LabOutcome.ok(next, null);
  }

  // ----------------------------------------------------------------- results

  /// L-06 · save a draft for a booking whose specimen was collected.
  Future<LabOutcome> saveDraft(String bookingId, {required List<AnalyteRow> rows, String comment = ''}) async {
    final b = _booking(bookingId);
    if (b == null) return const LabOutcome.fail('not-found');
    if (b.specimenStatus != SpecimenStatus.collected &&
        b.specimenStatus != SpecimenStatus.inProgress) {
      return const LabOutcome.fail('not-collected');
    }
    if (_activeFor(bookingId) != null) return const LabOutcome.fail('report-exists');
    final errors = validate(rows);
    if (errors.isNotEmpty) return LabOutcome.fail('invalid-results', errors: errors);
    if (comment.length > resultLimits['comment']!) {
      return const LabOutcome.fail('text-too-long');
    }
    final now = DateTime.now();
    final report = LabResult(
      id: 'LR-${_nextReport++}',
      bookingId: b.id,
      patientId: b.patientId,
      patientName: b.patientName,
      testName: b.testName,
      encounter: b.encounter,
      specimenBarcode: b.specimen?.barcode ?? '',
      date: now,
      status: LabReportStatus.draft,
      rows: cleanRows(rows),
      comment: comment.trim(),
      authorId: LabDemo.userId,
      authorName: LabDemo.userName,
      history: [
        LabReportEvent(
            status: LabReportStatus.draft, at: now, by: LabDemo.userName, note: 'حفظ المسودة'),
      ],
    );
    _results.add(report);
    return LabOutcome.ok(b, report);
  }

  Future<LabOutcome> updateDraft(String reportId, {required List<AnalyteRow> rows, String? comment}) async {
    final r = _result(reportId);
    if (r == null) return const LabOutcome.fail('not-found');
    if (r.status != LabReportStatus.draft) return const LabOutcome.fail('not-a-draft');
    final errors = validate(rows);
    if (errors.isNotEmpty) return LabOutcome.fail('invalid-results', errors: errors);
    if (comment != null && comment.length > resultLimits['comment']!) {
      return const LabOutcome.fail('text-too-long');
    }
    final next = r.copyWith(
      rows: cleanRows(rows),
      comment: comment?.trim(),
      history: [
        ...r.history,
        LabReportEvent(
            status: LabReportStatus.draft,
            at: DateTime.now(),
            by: LabDemo.userName,
            note: 'تحديث المسودة'),
      ],
    );
    _saveResult(next);
    return LabOutcome.ok(null, next);
  }

  Future<LabOutcome> submit(String reportId) async {
    final r = _result(reportId);
    if (r == null) return const LabOutcome.fail('not-found');
    if (r.status != LabReportStatus.draft) return const LabOutcome.fail('not-a-draft');
    final errors = validate(r.rows);
    if (errors.isNotEmpty) return LabOutcome.fail('invalid-results', errors: errors);
    final now = DateTime.now();
    final next = r.copyWith(
      status: LabReportStatus.underReview,
      returnedReason: '',
      submittedById: LabDemo.userId,
      submittedByName: LabDemo.userName,
      history: [
        ...r.history,
        LabReportEvent(
            status: LabReportStatus.underReview,
            at: now,
            by: LabDemo.userName,
            note: 'أُرسلت للمراجعة'),
      ],
    );
    _saveResult(next);
    return LabOutcome.ok(null, next);
  }

  Future<LabOutcome> approve(String reportId) async {
    final r = _result(reportId);
    if (r == null) return const LabOutcome.fail('not-found');
    if (!LabDemo.isReviewer) return const LabOutcome.fail('reviewer-role-required');
    if (_ownWork(r)) return const LabOutcome.fail('self-review-not-allowed');
    if (r.status != LabReportStatus.underReview) {
      return const LabOutcome.fail('not-under-review');
    }
    final now = DateTime.now();
    final next = r.copyWith(
      status: LabReportStatus.reviewed,
      reviewedByName: LabDemo.userName,
      history: [
        ...r.history,
        LabReportEvent(
            status: LabReportStatus.reviewed,
            at: now,
            by: LabDemo.userName,
            note: 'تمت المراجعة · لم تصدر بعد'),
      ],
    );
    _saveResult(next);
    return LabOutcome.ok(null, next);
  }

  Future<LabOutcome> reject(String reportId, {required String reason}) async {
    final r = _result(reportId);
    if (r == null) return const LabOutcome.fail('not-found');
    if (!LabDemo.isReviewer) return const LabOutcome.fail('reviewer-role-required');
    if (_ownWork(r)) return const LabOutcome.fail('self-review-not-allowed');
    if (r.status != LabReportStatus.underReview) {
      return const LabOutcome.fail('not-under-review');
    }
    final why = reason.trim();
    if (why.length < rejectReasonMin) return const LabOutcome.fail('reason-required');
    if (why.length > resultLimits['comment']!) return const LabOutcome.fail('text-too-long');
    final now = DateTime.now();
    final next = r.copyWith(
      status: LabReportStatus.draft,
      returnedReason: why,
      returnedBy: LabDemo.userName,
      history: [
        ...r.history,
        LabReportEvent(
            status: LabReportStatus.draft,
            at: now,
            by: LabDemo.userName,
            note: 'أعيدت للتصحيح · $why'),
      ],
    );
    _saveResult(next);
    return LabOutcome.ok(null, next);
  }

  Future<LabOutcome> release(String reportId) async {
    final r = _result(reportId);
    if (r == null) return const LabOutcome.fail('not-found');
    if (!LabDemo.isReviewer) return const LabOutcome.fail('reviewer-role-required');
    if (_ownWork(r)) return const LabOutcome.fail('self-review-not-allowed');
    if (r.status == LabReportStatus.underReview) {
      return const LabOutcome.fail('review-first');
    }
    if (r.status != LabReportStatus.reviewed) return const LabOutcome.fail('not-reviewed');
    final now = DateTime.now();
    final next = r.copyWith(
      status: LabReportStatus.released,
      releasedByName: LabDemo.userName,
      history: [
        ...r.history,
        LabReportEvent(
            status: LabReportStatus.released,
            at: now,
            by: LabDemo.userName,
            note: 'صدرت للمريض'),
      ],
    );
    _saveResult(next);
    // The specimen is now resulted, which keeps the pipeline counts honest.
    final b = _booking(r.bookingId);
    if (b != null && b.specimen != null && b.specimen!.status != SpecimenStatus.resulted) {
      _saveBooking(b.copyWith(
        specimen: b.specimen!.copyWith(status: SpecimenStatus.resulted),
      ));
    }
    return LabOutcome.ok(null, next);
  }

  bool _ownWork(LabResult r) =>
      r.authorId == LabDemo.userId || r.submittedById == LabDemo.userId;

  // -------------------------------------------------------------- validation

  /// Blank rows are ignored; at least one row is required. Nothing is ever
  /// pre-filled or generated.
  static List<RowError> validate(List<AnalyteRow> rows) {
    final cleaned = cleanRows(rows);
    final errors = <RowError>[];
    if (cleaned.isEmpty) {
      return const [RowError(-1, 'rows', 'no-results')];
    }
    if (cleaned.length > resultLimits['rows']!) {
      errors.add(const RowError(-1, 'rows', 'too-many-rows'));
    }
    for (var i = 0; i < cleaned.length; i++) {
      final r = cleaned[i];
      if (r.test.isEmpty) errors.add(RowError(i, 'test', 'required'));
      if (r.value.isEmpty) {
        errors.add(RowError(i, 'value', 'required'));
      } else if (_numericStart.hasMatch(r.value) && !_numeric.hasMatch(r.value)) {
        errors.add(RowError(i, 'value', 'number-format'));
      }
      if (r.test.length > resultLimits['test']!) errors.add(RowError(i, 'test', 'too-long'));
      if (r.value.length > resultLimits['value']!) errors.add(RowError(i, 'value', 'too-long'));
      if (r.unit.length > resultLimits['unit']!) errors.add(RowError(i, 'unit', 'too-long'));
      if (r.range.length > resultLimits['range']!) errors.add(RowError(i, 'range', 'too-long'));
      if (!flagCodes.contains(r.flag)) {
        errors.add(RowError(i, 'flag', 'flag-not-in-code-list'));
      }
    }
    return errors;
  }

  static List<AnalyteRow> cleanRows(List<AnalyteRow> rows) => rows
      .map((r) => AnalyteRow(
            test: r.test.trim(),
            value: r.value.trim(),
            unit: r.unit.trim(),
            range: r.range.trim(),
            flag: r.flag.trim(),
          ))
      .where((r) => !r.isBlank)
      .toList();

  static bool isToday(DateTime day, DateTime today) => Fmt.iso(day) == Fmt.iso(today);
}

/// The laboratory's error codes as lab staff read them.
String labErrorText(String? code, bool ar) {
  switch (code) {
    case 'not-found':
      return ar ? 'لم يُعثر على السجل.' : 'The record was not found.';
    case 'role-not-allowed':
      return ar ? 'لا يسمح دورك بهذا الإجراء.' : 'Your role cannot do this.';
    case 'not-a-lab-booking':
      return ar ? 'هذا ليس حجز تحاليل.' : 'This is not a lab booking.';
    case 'not-arrived':
      return ar
          ? 'لم يسجل مكتب استقبال المعمل حضور المريض بعد.'
          : 'The patient has not been checked in by the lab front desk yet.';
    case 'already-collected':
      return ar ? 'تم سحب العينة بالفعل.' : 'The specimen has already been collected.';
    case 'barcode-required':
      return ar ? 'امسح أو اكتب الباركود الخاص بالعينة.' : 'Scan or type the specimen barcode.';
    case 'barcode-format':
      return ar
          ? 'الباركود من 4 إلى 32 حرفًا أو رقمًا أو شرطة.'
          : 'Barcodes use 4–32 letters, digits or dashes.';
    case 'barcode-in-use':
      return ar ? 'هذا الباركود مستخدم لعينة أخرى.' : 'This barcode is already used for another specimen.';
    case 'type-required':
      return ar ? 'اختر نوع العينة.' : 'Choose the specimen type.';
    case 'not-collected':
      return ar ? 'اسحب العينة أولًا.' : 'Collect the specimen first.';
    case 'report-exists':
      return ar ? 'توجد نتيجة لهذا الحجز بالفعل.' : 'A result already exists for this booking.';
    case 'invalid-results':
      return ar ? 'راجع صفوف النتائج المحددة.' : 'Check the highlighted result rows.';
    case 'not-a-draft':
      return ar ? 'يمكن تعديل المسودة فقط.' : 'Only a draft can be changed.';
    case 'reviewer-role-required':
      return ar
          ? 'يمكن فقط لأعضاء الفريق الحاصلين على دور المراجع التشخيصي مراجعة النتائج أو إصدارها.'
          : 'Only staff with the diagnostic reviewer role can review or release results.';
    case 'self-review-not-allowed':
      return ar
          ? 'أنت من أدخل هذه النتيجة أو أرسلها، لذلك يجب أن يراجعها ويصدرها مراجع آخر.'
          : 'You entered or submitted this result, so another reviewer must review and release it.';
    case 'not-under-review':
      return ar ? 'هذه النتيجة ليست بانتظار المراجعة.' : 'This result is not waiting for review.';
    case 'review-first':
      return ar ? 'راجع النتيجة قبل إصدارها.' : 'Review the result before releasing it.';
    case 'not-reviewed':
      return ar ? 'يمكن إصدار النتيجة بعد مراجعتها فقط.' : 'Only a reviewed result can be released.';
    case 'reason-required':
      return ar ? 'اكتب سببًا من $rejectReasonMin أحرف على الأقل.' : 'Write a reason of at least $rejectReasonMin characters.';
    case 'text-too-long':
      return ar ? 'اجعل النص أقصر.' : 'Keep the text shorter.';
    default:
      return ar ? 'تعذّر تنفيذ الإجراء.' : 'The action could not be completed.';
  }
}

/// Wording for one validation code inside a result row.
String rowErrorText(String code, bool ar) {
  switch (code) {
    case 'required':
      return ar ? 'مطلوب' : 'Required';
    case 'number-format':
      return ar ? 'استخدم رقمًا مثل 4.2 أو <0.5' : 'Use a number such as 4.2 or <0.5';
    case 'too-long':
      return ar ? 'طويل جدًا' : 'Too long';
    case 'flag-not-in-code-list':
      return ar ? 'استخدم رمزًا من قائمة المعمل' : 'Use a flag from the lab code list';
    case 'no-results':
      return ar ? 'أدخل مكوّنًا واحدًا على الأقل مع قيمته.' : 'Enter at least one analyte with its value.';
    default:
      return code;
  }
}
