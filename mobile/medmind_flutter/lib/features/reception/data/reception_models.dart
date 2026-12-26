import '../../../core/util/fmt.dart';

/// Front-desk (reception) data. Everything here is demo data: the backend has
/// no front-desk day list, no check-in / complete contract and no escalation
/// queue yet (GAP-07, GAP-08), so the receptionist portal runs on the same
/// sample shape the web front desk uses.

/// Appointment status as the front desk shows it. The backend enum is
/// Confirmed · Pending · Completed · Cancelled · No Show; "Checked In" is the
/// desk's own arrival step (documented as GAP-08 on the web side too).
enum DeskStatus { pending, confirmed, checkedIn, completed, cancelled }

const _deskStatusApi = {
  DeskStatus.pending: 'Pending',
  DeskStatus.confirmed: 'Confirmed',
  DeskStatus.checkedIn: 'Checked In',
  DeskStatus.completed: 'Completed',
  DeskStatus.cancelled: 'Cancelled',
};

DeskStatus deskStatusFrom(String? value) {
  final v = (value ?? '').trim().toLowerCase().replaceAll('_', ' ');
  for (final e in _deskStatusApi.entries) {
    if (e.value.toLowerCase() == v) return e.key;
  }
  return DeskStatus.pending;
}

String deskStatusApi(DeskStatus s) => _deskStatusApi[s]!;

String deskStatusLabel(DeskStatus s, bool ar) {
  switch (s) {
    case DeskStatus.pending:
      return ar ? 'معلق' : 'Pending';
    case DeskStatus.confirmed:
      return ar ? 'مؤكد' : 'Confirmed';
    case DeskStatus.checkedIn:
      return ar ? 'تم الحضور' : 'Checked In';
    case DeskStatus.completed:
      return ar ? 'مكتمل' : 'Completed';
    case DeskStatus.cancelled:
      return ar ? 'ملغي' : 'Cancelled';
  }
}

/// One line of the booking's administrative history.
class DeskEvent {
  const DeskEvent({
    required this.status,
    required this.at,
    required this.by,
    this.note,
  });

  final DeskStatus status;
  final DateTime at;
  final String by;
  final String? note;
}

/// A booking as the front desk sees it: administrative fields only, never the
/// visit notes or anything clinical.
class DeskAppointment {
  const DeskAppointment({
    required this.id,
    required this.encounter,
    required this.patientId,
    required this.patientName,
    required this.patientPhone,
    required this.doctorId,
    required this.doctorName,
    required this.specialty,
    required this.branch,
    required this.date,
    required this.time,
    required this.status,
    this.online = false,
    this.walkIn = false,
    this.fromPatientApp = true,
    this.cancelReasonCode,
    this.cancelNote,
    this.previousDate,
    this.previousTime,
    this.history = const [],
  });

  final String id;
  final String encounter;
  final String patientId;
  final String patientName;
  final String patientPhone;
  final String doctorId;
  final String doctorName;
  final String specialty;
  final String branch;
  final DateTime date;
  final String time;
  final DeskStatus status;
  final bool online;
  final bool walkIn;
  final bool fromPatientApp;
  final String? cancelReasonCode;
  final String? cancelNote;

  /// Set after a reschedule, so the details sheet can show the previous time.
  final DateTime? previousDate;
  final String? previousTime;
  final List<DeskEvent> history;

  String get whatFor => specialty.isEmpty ? doctorName : '$doctorName · $specialty';

  DeskAppointment copyWith({
    DateTime? date,
    String? time,
    DeskStatus? status,
    String? cancelReasonCode,
    String? cancelNote,
    DateTime? previousDate,
    String? previousTime,
    List<DeskEvent>? history,
  }) =>
      DeskAppointment(
        id: id,
        encounter: encounter,
        patientId: patientId,
        patientName: patientName,
        patientPhone: patientPhone,
        doctorId: doctorId,
        doctorName: doctorName,
        specialty: specialty,
        branch: branch,
        date: date ?? this.date,
        time: time ?? this.time,
        status: status ?? this.status,
        online: online,
        walkIn: walkIn,
        fromPatientApp: fromPatientApp,
        cancelReasonCode: cancelReasonCode ?? this.cancelReasonCode,
        cancelNote: cancelNote ?? this.cancelNote,
        previousDate: previousDate ?? this.previousDate,
        previousTime: previousTime ?? this.previousTime,
        history: history ?? this.history,
      );
}

/// Coded staff cancellation reasons (F-11 on the web front desk).
class DeskCancelReason {
  const DeskCancelReason(this.id, this.ar, this.en);
  final String id;
  final String ar;
  final String en;
}

const deskCancelReasons = <DeskCancelReason>[
  DeskCancelReason('patient-asked', 'طلب المريض الإلغاء', 'Patient asked to cancel'),
  DeskCancelReason('doctor-unavailable', 'الطبيب غير متاح', 'Doctor unavailable'),
  DeskCancelReason('duplicate-booking', 'حجز مكرر', 'Duplicate booking'),
  DeskCancelReason('not-reachable', 'تعذّر الوصول إلى المريض للتأكيد', 'Could not reach the patient'),
  DeskCancelReason('other', 'سبب آخر', 'Other reason'),
];

String deskCancelReasonLabel(String? code, bool ar) {
  for (final r in deskCancelReasons) {
    if (r.id == code) return ar ? r.ar : r.en;
  }
  return '';
}

/// Escalations a patient sent to this desk. Same lifecycle as the web queue:
/// Open → Assigned → Resolved.
enum EscStatus { open, assigned, resolved }

String escStatusLabel(EscStatus s, bool ar) {
  switch (s) {
    case EscStatus.open:
      return ar ? 'مفتوح' : 'Open';
    case EscStatus.assigned:
      return ar ? 'تم الإسناد' : 'Assigned';
    case EscStatus.resolved:
      return ar ? 'تم الحل' : 'Resolved';
  }
}

class EscTopic {
  const EscTopic(this.id, this.ar, this.en);
  final String id;
  final String ar;
  final String en;
}

const escTopics = <EscTopic>[
  EscTopic('booking', 'حجز أو موعد', 'Booking or appointment'),
  EscTopic('unanswered', 'سؤال لم يُجب عنه المساعد', 'Question the assistant could not answer'),
  EscTopic('access', 'الحساب أو الدخول', 'Account or access'),
  EscTopic('other', 'موضوع آخر', 'Something else'),
];

String escTopicLabel(String id, bool ar) {
  for (final t in escTopics) {
    if (t.id == id) return ar ? t.ar : t.en;
  }
  return ar ? 'موضوع آخر' : 'Something else';
}

class EscEvent {
  const EscEvent({required this.status, required this.at, required this.by, this.note});
  final EscStatus status;
  final DateTime at;
  final String by;
  final String? note;
}

class DeskEscalation {
  const DeskEscalation({
    required this.ref,
    required this.patientId,
    required this.patientName,
    required this.topic,
    required this.note,
    required this.receivedAt,
    required this.status,
    this.assignee,
    this.resolution,
    this.history = const [],
  });

  final String ref;
  final String patientId;
  final String patientName;
  final String topic;
  final String note;
  final DateTime receivedAt;
  final EscStatus status;
  final String? assignee;
  final String? resolution;
  final List<EscEvent> history;

  bool get isActive => status != EscStatus.resolved;

  DeskEscalation copyWith({
    EscStatus? status,
    String? assignee,
    String? resolution,
    List<EscEvent>? history,
  }) =>
      DeskEscalation(
        ref: ref,
        patientId: patientId,
        patientName: patientName,
        topic: topic,
        note: note,
        receivedAt: receivedAt,
        status: status ?? this.status,
        assignee: assignee ?? this.assignee,
        resolution: resolution ?? this.resolution,
        history: history ?? this.history,
      );
}

/// A doctor at this facility, for the "doctor or service" filter.
class DeskDoctor {
  const DeskDoctor(this.id, this.name, this.specialty);
  final String id;
  final String name;
  final String specialty;
}

/// What a reception screen reads. Counts and lists are derived here so the
/// screens only render.
class DeskSnapshot {
  const DeskSnapshot({
    required this.appointments,
    required this.escalations,
    required this.doctors,
    required this.branches,
    required this.today,
    required this.deskDay,
  });

  final List<DeskAppointment> appointments;
  final List<DeskEscalation> escalations;
  final List<DeskDoctor> doctors;
  final List<String> branches;
  final DateTime today;

  /// The desk works one clinic day: today, or the next clinic day when the
  /// facility is closed today (Fridays and Saturdays here).
  final DateTime deskDay;

  List<DeskAppointment> get active =>
      appointments.where((a) => a.status != DeskStatus.cancelled).toList();

  List<DeskAppointment> onDay(DateTime day) {
    final d = Fmt.iso(day);
    return appointments.where((a) => Fmt.iso(a.date) == d).toList()
      ..sort((a, b) => a.time.compareTo(b.time));
  }

  int countOn(DateTime day, Set<DeskStatus> statuses) => appointments
      .where((a) => Fmt.iso(a.date) == Fmt.iso(day) && statuses.contains(a.status))
      .length;

  List<DeskAppointment> get pendingRequests => appointments
      .where((a) => a.status == DeskStatus.pending)
      .toList()
    ..sort((a, b) => '${Fmt.iso(a.date)}${a.time}'.compareTo('${Fmt.iso(b.date)}${b.time}'));

  int get pendingCount => pendingRequests.length;
  int get confirmedNotArrived => countOn(deskDay, {DeskStatus.confirmed});
  int get waitingNow => countOn(deskDay, {DeskStatus.checkedIn});
  int get completedToday => countOn(deskDay, {DeskStatus.completed});
  int get walkInsToday =>
      countOn(deskDay, {DeskStatus.confirmed, DeskStatus.checkedIn, DeskStatus.completed, DeskStatus.pending}) == 0
          ? 0
          : appointments
              .where((a) =>
                  a.walkIn &&
                  Fmt.iso(a.date) == Fmt.iso(deskDay) &&
                  a.status != DeskStatus.cancelled)
              .length;

  List<DeskEscalation> get activeEscalations =>
      escalations.where((e) => e.isActive).toList();

  DeskAppointment? byId(String id) {
    for (final a in appointments) {
      if (a.id == id) return a;
    }
    return null;
  }

  DeskEscalation? escalationByRef(String ref) {
    for (final e in escalations) {
      if (e.ref == ref) return e;
    }
    return null;
  }

  /// Bookings for one queue view, newest filter first. [includePast] lets the
  /// desk look at older dates.
  List<DeskAppointment> queue(
    DeskStatus? status, {
    String query = '',
    DateTime? date,
    String? doctorId,
    bool includePast = false,
  }) {
    final needle = query.trim().toLowerCase();
    final rows = appointments.where((a) {
      if (status != null && a.status != status) return false;
      if (date != null && Fmt.iso(a.date) != Fmt.iso(date)) return false;
      if (!includePast && status == DeskStatus.pending && Fmt.iso(a.date).compareTo(Fmt.iso(today)) < 0) {
        return false;
      }
      if (doctorId != null && doctorId.isNotEmpty && a.doctorId != doctorId) return false;
      if (needle.isNotEmpty) {
        final hay = [a.id, a.encounter, a.patientId, a.patientName, a.patientPhone, a.doctorName]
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

  /// Free half-hour slots for a doctor on a day, minus what is already booked.
  List<String> freeSlots(String doctorId, DateTime day) {
    const all = <String>[
      '09:00', '09:30', '10:00', '10:30', '11:00', '11:30', '12:00', '12:30',
      '13:00', '13:30', '14:00', '14:30', '15:00', '15:30', '16:00', '16:30',
    ];
    final taken = appointments
        .where((a) =>
            a.doctorId == doctorId &&
            Fmt.iso(a.date) == Fmt.iso(day) &&
            a.status != DeskStatus.cancelled)
        .map((a) => a.time)
        .toSet();
    return all.where((t) => !taken.contains(t)).toList();
  }
}

/// Result of a desk operation: the record when it worked, a coded error when
/// it did not.
class DeskOutcome {
  const DeskOutcome.ok(this.record) : error = null, ok = true;
  const DeskOutcome.done()
      : record = null,
        error = null,
        ok = true;
  const DeskOutcome.fail(this.error)
      : record = null,
        ok = false;

  final bool ok;
  final DeskAppointment? record;
  final String? error;
}
