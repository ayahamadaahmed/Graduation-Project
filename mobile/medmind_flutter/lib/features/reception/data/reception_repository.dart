import '../../../core/config/app_config.dart';
import '../../../core/state/load_cubit.dart';
import '../../../core/util/fmt.dart';
import 'reception_demo.dart';
import 'reception_models.dart';

/// The front desk's operations. Nothing here talks to a server: the backend
/// has no day worklist, check-in / complete contract or escalation queue yet
/// (GAP-07, GAP-08), so every rule below runs on the demo state in memory —
/// exactly like the web front desk's demo store. A real backend has to enforce
/// the same role, tenant and status rules server-side.
///
/// Rules kept from the web front desk:
///   Pending    → Confirmed    front desk
///   Pending    → Cancelled    front desk (coded reason)
///   Confirmed  → Cancelled    front desk (coded reason)
///   Confirmed  → Checked In   front desk, in person, on the desk day only
///   Checked In → Completed    front desk
///   Checked In → Cancelled    front desk
///   reschedule keeps the status (a request stays a request)
/// Completed and Cancelled are final.
class ReceptionRepository {
  ReceptionRepository() {
    final now = DateTime.now();
    _today = DateTime(now.year, now.month, now.day);
    _deskDay = _workdayOnOrAfter(_today);
    if (AppConfig.useDemoData) {
      _appointments.addAll(ReceptionDemo.appointments(_deskDay, _today));
      _escalations.addAll(ReceptionDemo.escalations(_deskDay));
    }
  }

  late final DateTime _today;
  late final DateTime _deskDay;
  final List<DeskAppointment> _appointments = [];
  final List<DeskEscalation> _escalations = [];
  int _walkInSeq = 9000;

  /// Who is acting, for the history lines. The staff profile carries no name
  /// yet, so this is the desk's role label.
  String actorName = 'الاستقبال';

  static const int textMax = 500;
  static const int noteMax = 280;

  DateTime get today => _today;
  DateTime get deskDay => _deskDay;

  /// Today, or the next clinic day when the facility is closed today
  /// (Friday and Saturday here, as on the web desk).
  static DateTime _workdayOnOrAfter(DateTime d) {
    var day = d;
    while (day.weekday == DateTime.friday || day.weekday == DateTime.saturday) {
      day = day.add(const Duration(days: 1));
    }
    return day;
  }

  bool get _isDeskDay {
    final now = DateTime.now();
    final today = DateTime(now.year, now.month, now.day);
    return Fmt.iso(today) == Fmt.iso(_deskDay);
  }

  Result<DeskSnapshot> snapshot() => Result(
        DeskSnapshot(
          appointments: List.unmodifiable(_appointments),
          escalations: List.unmodifiable(_escalations),
          doctors: ReceptionDemo.doctors,
          branches: ReceptionDemo.branches,
          today: _today,
          deskDay: _deskDay,
        ),
        demo: AppConfig.useDemoData,
      );

  List<DeskPatient> get patients => ReceptionDemo.patients;

  DeskAppointment? _byId(String id) {
    for (final a in _appointments) {
      if (a.id == id) return a;
    }
    return null;
  }

  int _indexOf(String id) => _appointments.indexWhere((a) => a.id == id);

  bool _isFinal(DeskStatus s) =>
      s == DeskStatus.completed || s == DeskStatus.cancelled;

  DeskOutcome _set(String id, DeskAppointment next) {
    final i = _indexOf(id);
    if (i < 0) return const DeskOutcome.fail('not-found');
    _appointments[i] = next;
    return DeskOutcome.ok(next);
  }

  DeskEvent _entry(DeskStatus status, {String? note}) =>
      DeskEvent(status: status, at: DateTime.now(), by: actorName, note: note);

  // ------------------------------------------------------------------ steps

  Future<DeskOutcome> confirm(String id) async {
    final a = _byId(id);
    if (a == null) return const DeskOutcome.fail('not-found');
    if (a.status == DeskStatus.confirmed) return const DeskOutcome.fail('already');
    if (_isFinal(a.status) || a.status != DeskStatus.pending) {
      return const DeskOutcome.fail('invalid-transition');
    }
    return _set(
      id,
      a.copyWith(
        status: DeskStatus.confirmed,
        history: [...a.history, _entry(DeskStatus.confirmed, note: 'أكّده مكتب الاستقبال')],
      ),
    );
  }

  Future<DeskOutcome> checkIn(String id) async {
    final a = _byId(id);
    if (a == null) return const DeskOutcome.fail('not-found');
    if (a.status == DeskStatus.checkedIn) return const DeskOutcome.fail('already');
    if (_isFinal(a.status) || a.status != DeskStatus.confirmed) {
      return const DeskOutcome.fail('invalid-transition');
    }
    if (a.online) return const DeskOutcome.fail('online-no-check-in');
    if (!_isDeskDay || Fmt.iso(a.date) != Fmt.iso(_deskDay)) {
      return const DeskOutcome.fail('not-desk-day');
    }
    return _set(
      id,
      a.copyWith(
        status: DeskStatus.checkedIn,
        history: [...a.history, _entry(DeskStatus.checkedIn, note: 'وصل المريض')],
      ),
    );
  }

  Future<DeskOutcome> complete(String id) async {
    final a = _byId(id);
    if (a == null) return const DeskOutcome.fail('not-found');
    if (a.status == DeskStatus.completed) return const DeskOutcome.fail('already');
    if (_isFinal(a.status) || a.status != DeskStatus.checkedIn) {
      return const DeskOutcome.fail('invalid-transition');
    }
    return _set(
      id,
      a.copyWith(
        status: DeskStatus.completed,
        history: [...a.history, _entry(DeskStatus.completed, note: 'اكتملت الزيارة')],
      ),
    );
  }

  Future<DeskOutcome> cancel(String id, {required String code, String note = ''}) async {
    final a = _byId(id);
    if (a == null) return const DeskOutcome.fail('not-found');
    if (code.isEmpty) return const DeskOutcome.fail('reason-required');
    if (note.length > textMax) return const DeskOutcome.fail('text-too-long');
    if (_isFinal(a.status)) return const DeskOutcome.fail('final-status');
    final label = deskCancelReasonLabel(code, false);
    return _set(
      id,
      a.copyWith(
        status: DeskStatus.cancelled,
        cancelReasonCode: code,
        cancelNote: note.trim(),
        history: [
          ...a.history,
          _entry(DeskStatus.cancelled, note: 'ألغاه مكتب الاستقبال · $label'),
        ],
      ),
    );
  }

  Future<DeskOutcome> reschedule(
    String id, {
    required DateTime date,
    required String time,
    required String reason,
  }) async {
    final a = _byId(id);
    if (a == null) return const DeskOutcome.fail('not-found');
    if (reason.trim().isEmpty) return const DeskOutcome.fail('reason-required');
    if (reason.length > textMax) return const DeskOutcome.fail('text-too-long');
    if (a.status != DeskStatus.pending && a.status != DeskStatus.confirmed) {
      return const DeskOutcome.fail('not-reschedulable');
    }
    if (time.isEmpty) return const DeskOutcome.fail('missing');
    if (Fmt.iso(date) == Fmt.iso(a.date) && time == a.time) {
      return const DeskOutcome.fail('same-slot');
    }
    final now = DateTime.now();
    if (Fmt.iso(date) == Fmt.iso(_today) && time.compareTo(_nowTime(now)) < 0) {
      return const DeskOutcome.fail('past-slot');
    }
    final taken = _appointments.any((x) =>
        x.id != a.id &&
        x.doctorId == a.doctorId &&
        Fmt.iso(x.date) == Fmt.iso(date) &&
        x.time == time &&
        x.status != DeskStatus.cancelled);
    if (taken) return const DeskOutcome.fail('slot-unavailable');
    return _set(
      id,
      a.copyWith(
        date: date,
        time: time,
        previousDate: a.date,
        previousTime: a.time,
        history: [
          ...a.history,
          _entry(a.status, note: 'نُقل من ${Fmt.iso(a.date)} ${a.time} إلى ${Fmt.iso(date)} $time · ${reason.trim()}'),
        ],
      ),
    );
  }

  Future<DeskOutcome> registerWalkIn({
    required String patientId,
    required String patientName,
    required String patientPhone,
    required String doctorId,
    required DateTime date,
    required String time,
    String reason = '',
  }) async {
    if (patientName.trim().isEmpty) return const DeskOutcome.fail('missing-patient');
    if (doctorId.isEmpty) return const DeskOutcome.fail('missing-doctor');
    if (time.isEmpty) return const DeskOutcome.fail('missing');
    DeskDoctor? doctor;
    for (final d in ReceptionDemo.doctors) {
      if (d.id == doctorId) doctor = d;
    }
    if (doctor == null) return const DeskOutcome.fail('missing-doctor');
    final taken = _appointments.any((x) =>
        x.doctorId == doctorId &&
        Fmt.iso(x.date) == Fmt.iso(date) &&
        x.time == time &&
        x.status != DeskStatus.cancelled);
    if (taken) return const DeskOutcome.fail('slot-unavailable');
    _walkInSeq += 1;
    final record = DeskAppointment(
      id: 'MM-2401-$_walkInSeq',
      encounter: 'ENC-2401-9$_walkInSeq',
      patientId: patientId.isEmpty ? 'WALK-$_walkInSeq' : patientId,
      patientName: patientName.trim(),
      patientPhone: patientPhone.trim(),
      doctorId: doctor.id,
      doctorName: doctor.name,
      specialty: doctor.specialty,
      branch: ReceptionDemo.branches.first,
      date: date,
      time: time,
      status: DeskStatus.confirmed,
      walkIn: true,
      fromPatientApp: false,
      history: [
        _entry(DeskStatus.confirmed, note: reason.trim().isEmpty ? 'زائر بدون موعد' : 'زائر بدون موعد · ${reason.trim()}'),
      ],
    );
    _appointments.add(record);
    return DeskOutcome.ok(record);
  }

  // ------------------------------------------------------------ escalations

  Future<DeskOutcome> assignEscalation(String ref) async {
    final i = _escalations.indexWhere((e) => e.ref == ref);
    if (i < 0) return const DeskOutcome.fail('not-found');
    final e = _escalations[i];
    if (e.status != EscStatus.open) return const DeskOutcome.fail('invalid-transition');
    final next = e.copyWith(
      status: EscStatus.assigned,
      assignee: actorName,
      history: [...e.history, EscEvent(status: EscStatus.assigned, at: DateTime.now(), by: actorName)],
    );
    _escalations[i] = next;
    return const DeskOutcome.done();
  }

  /// Assign and resolve return no appointment; the screens only need ok/error.
  Future<DeskOutcome> resolveEscalation(String ref, {required String note}) async {
    final i = _escalations.indexWhere((e) => e.ref == ref);
    if (i < 0) return const DeskOutcome.fail('not-found');
    final e = _escalations[i];
    if (note.trim().isEmpty) return const DeskOutcome.fail('resolution-note-required');
    if (note.length > noteMax) return const DeskOutcome.fail('text-too-long');
    if (e.status != EscStatus.assigned) return const DeskOutcome.fail('invalid-transition');
    _escalations[i] = e.copyWith(
      status: EscStatus.resolved,
      resolution: note.trim(),
      history: [
        ...e.history,
        EscEvent(status: EscStatus.resolved, at: DateTime.now(), by: actorName, note: note.trim()),
      ],
    );
    return const DeskOutcome.done();
  }

  static String _nowTime(DateTime now) =>
      '${now.hour.toString().padLeft(2, '0')}:${now.minute.toString().padLeft(2, '0')}';
}

/// The desk's error codes as the front desk words them.
String deskErrorText(String? code, bool ar) {
  switch (code) {
    case 'not-found':
      return ar ? 'لم يُعثر على الحجز.' : 'The booking was not found.';
    case 'already':
      return ar ? 'لم يتغير شيء — الحالة نفسها بالفعل.' : 'Nothing changed — it already has this status.';
    case 'final-status':
      return ar ? 'هذا الموعد مغلق بالفعل.' : 'This appointment is already closed.';
    case 'invalid-transition':
      return ar ? 'هذا التغيير غير مسموح من الحالة الحالية.' : 'That change is not allowed from the current status.';
    case 'not-desk-day':
      return ar
          ? 'يمكن تسجيل حضور المريض في يوم الزيارة فقط.'
          : 'Patients can be checked in on the day of their visit only.';
    case 'online-no-check-in':
      return ar
          ? 'الزيارات عن بُعد لا تحتاج إلى تسجيل حضور.'
          : 'Online visits have no front-desk check-in.';
    case 'reason-required':
      return ar ? 'اختر سببًا للمتابعة.' : 'Choose a reason to continue.';
    case 'text-too-long':
      return ar ? 'اجعل النص أقصر.' : 'Keep the text shorter.';
    case 'same-slot':
      return ar ? 'هذا هو الموعد الحالي. اختر وقتًا مختلفًا.' : 'That is the current time. Choose a different one.';
    case 'slot-unavailable':
      return ar ? 'هذا الوقت غير متاح. اختر وقتًا آخر.' : 'That time is not free. Choose another time.';
    case 'past-slot':
      return ar ? 'انقضى هذا الوقت. اختر وقتًا آخر.' : 'That time has passed. Choose another time.';
    case 'not-reschedulable':
      return ar
          ? 'يمكن نقل الحجوزات القادمة المعلقة أو المؤكدة فقط.'
          : 'Only upcoming pending or confirmed bookings can be moved.';
    case 'missing-patient':
      return ar ? 'اختر مريضًا أو أدخل اسمًا.' : 'Choose a patient or enter a name.';
    case 'missing-doctor':
      return ar ? 'اختر طبيبًا.' : 'Choose a doctor.';
    case 'missing':
      return ar ? 'اختر وقتًا.' : 'Choose a time.';
    case 'resolution-note-required':
      return ar
          ? 'أضف ملاحظة قصيرة للمريض قبل الحل.'
          : 'Add a short note for the patient before resolving.';
    default:
      return ar ? 'تعذّر تنفيذ التغيير.' : 'The change could not be made.';
  }
}
