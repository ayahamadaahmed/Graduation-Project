import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/reception_demo.dart';
import '../../data/reception_models.dart';
import '../../data/reception_repository.dart';
import '../widgets/desk_kit.dart';

/// Everything the front desk can do to a booking, wired to the repository.
/// Each dialog returns a short message for the screen's notice bar, or null
/// when the person closed it without changing anything.

String _who(BuildContext c, DeskAppointment a) => '${a.patientName} · ${a.id}';

/// Row actions — only the transitions the lifecycle allows for this desk.
class DeskActions extends StatelessWidget {
  const DeskActions({
    super.key,
    required this.appointment,
    required this.onResult,
    this.onDetails,
    this.onChanged,
    this.compact = false,
  });

  final DeskAppointment appointment;

  /// Shown in the screen's notice bar (success or the coded error).
  final void Function(String message, bool ok) onResult;
  final VoidCallback? onDetails;

  /// Called after a change so the screen reloads the snapshot.
  final VoidCallback? onChanged;
  final bool compact;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final repo = context.read<ReceptionRepository>();
    final a = appointment;
    final buttons = <Widget>[
      if (onDetails != null && !compact)
        MiniButton(context.t('التفاصيل', 'Details'), onTap: onDetails),
      if (a.status == DeskStatus.pending)
        MiniButton(context.t('تأكيد الطلب', 'Confirm'),
            kind: MiniButtonKind.primary,
            onTap: () async {
              final r = await repo.confirm(a.id);
              if (!context.mounted) return;
              if (!r.ok) {
                onResult(deskErrorText(r.error, ar), false);
                return;
              }
              onResult(
                  context.t(
                      'تم تأكيد ${_who(context, a)}. يرى المريض الحالة «مؤكد».',
                      '${_who(context, a)} confirmed. The patient now sees it as Confirmed.'),
                  true);
              onChanged?.call();
            }),
      if (a.status == DeskStatus.confirmed && !a.online)
        MiniButton(context.t('تسجيل الحضور', 'Check in'),
            kind: MiniButtonKind.primary,
            onTap: () async {
              final r = await repo.checkIn(a.id);
              if (!context.mounted) return;
              if (!r.ok) {
                onResult(deskErrorText(r.error, ar), false);
                return;
              }
              onResult(
                  context.t(
                      'تم تسجيل حضور ${_who(context, a)}. يظهر في قائمة الطبيب.',
                      '${_who(context, a)} checked in. It now shows on the doctor’s list.'),
                  true);
              onChanged?.call();
            }),
      if (a.status == DeskStatus.checkedIn)
        MiniButton(context.t('إنهاء الزيارة', 'Complete'),
            onTap: () async {
              final r = await repo.complete(a.id);
              if (!context.mounted) return;
              if (!r.ok) {
                onResult(deskErrorText(r.error, ar), false);
                return;
              }
              onResult(
                  context.t(
                      'اكتملت زيارة ${_who(context, a)}. تظهر في سجل المريض.',
                      '${_who(context, a)} completed. It now shows in the patient’s visits.'),
                  true);
              onChanged?.call();
            }),
      if (a.status == DeskStatus.pending || a.status == DeskStatus.confirmed)
        MiniButton(context.t('تغيير الموعد', 'Reschedule'),
            onTap: () async {
              final msg = await showRescheduleSheet(context, a);
              if (msg != null) {
                onResult(msg, true);
                onChanged?.call();
              }
            }),
      if (a.status != DeskStatus.completed && a.status != DeskStatus.cancelled)
        MiniButton(context.t('إلغاء…', 'Cancel…'),
            kind: MiniButtonKind.destructive,
            onTap: () async {
              final msg = await showCancelDialog(context, a);
              if (msg != null) {
                onResult(msg, true);
                onChanged?.call();
              }
            }),
    ];
    if (buttons.isEmpty) {
      return Text(
        a.status == DeskStatus.cancelled
            ? context.t('حجز ملغي — لا إجراءات متاحة.', 'Cancelled booking — no actions left.')
            : context.t('الزيارة مكتملة — لا إجراءات متاحة.', 'Visit completed — no actions left.'),
        style: AppText.helper(ar),
      );
    }
    return Wrap(spacing: T.s200, runSpacing: T.s200, children: buttons);
  }
}

/// F-10 · booking details for the front desk (administrative fields only).
Future<void> showDeskDetails(
  BuildContext context,
  DeskAppointment a, {
  required VoidCallback onChanged,
  required void Function(String message, bool ok) onResult,
}) {
  return showAppSheet<void>(
    context,
    title: context.t('الحجز ${a.id}', 'Booking ${a.id}'),
    builder: (c) {
      final ar = c.isAr;
      final reason = deskCancelReasonLabel(a.cancelReasonCode, ar);
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Row(children: [
          deskStatusPill(c, a.status),
          const SizedBox(width: T.s200),
          if (a.online) Text(c.t('زيارة عن بُعد', 'Online visit'), style: AppText.helper(ar)),
        ]),
        const SizedBox(height: T.s300),
        KvBlock(c.t('المرجع', 'Reference'), a.id, mono: true),
        KvBlock(c.t('الزيارة', 'Encounter'), a.encounter, mono: true),
        KvBlock(c.t('الموعد', 'Time'), '${Fmt.dayMonth(a.date, ar)} · ${a.time}'),
        if (a.previousDate != null)
          KvBlock(c.t('الموعد السابق', 'Previous time'),
              '${Fmt.dayMonth(a.previousDate!, ar)} · ${a.previousTime ?? ''}'),
        KvBlock(c.t('المريض', 'Patient'), '${a.patientName} · ${a.patientId}'),
        KvBlock(c.t('التواصل', 'Contact'),
            a.patientPhone.isEmpty ? c.t('غير مسجل', 'Not recorded') : a.patientPhone),
        KvBlock(c.t('الطبيب', 'Doctor'), a.whatFor),
        KvBlock(c.t('الفرع', 'Branch'), a.branch),
        KvBlock(c.t('نوع الزيارة', 'Visit type'),
            a.online ? c.t('عن بُعد', 'Online') : c.t('حضوري', 'In-person')),
        KvBlock(c.t('المصدر', 'Source'),
            a.fromPatientApp
                ? c.t('طلب من تطبيق المريض', 'Patient app request')
                : a.walkIn
                    ? c.t('زائر بدون موعد', 'Walk-in at the desk')
                    : c.t('مكتب الاستقبال', 'Front desk')),
        if (reason.isNotEmpty)
          KvBlock(c.t('سبب الإلغاء', 'Cancellation reason'),
              a.cancelNote == null || a.cancelNote!.isEmpty ? reason : '$reason — ${a.cancelNote}'),
        const SizedBox(height: T.s300),
        Text(c.t('ملاحظات الزيارة والسجل الطبي متاحة للطبيب فقط.',
            'Visit notes and the medical record are visible to the clinician only.'),
            style: AppText.helper(ar)),
        const SizedBox(height: T.s400),
        Text(c.t('السجل الإداري', 'Administrative history'), style: AppText.labelM(ar)),
        const SizedBox(height: T.s200),
        if (a.history.isEmpty)
          Text(c.t('لا توجد تغييرات مسجلة في هذا العرض.', 'No changes recorded in this demo.'),
              style: AppText.helper(ar))
        else
          for (final h in a.history)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '${deskStatusLabel(h.status, ar)} · ${Fmt.dayMonth(h.at, ar)} ${_hm(h.at)} · ${h.by}'
                '${h.note == null ? '' : ' — ${h.note}'}',
                style: AppText.helper(ar),
              ),
            ),
        const SizedBox(height: T.s400),
        DeskActions(
          appointment: a,
          compact: true,
          onResult: onResult,
          onChanged: () {
            Navigator.pop(c);
            onChanged();
          },
        ),
      ]);
    },
  );
}

String _hm(DateTime d) =>
    '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';

/// F-11 · cancel with a coded reason. Names the patient before it does it.
Future<String?> showCancelDialog(BuildContext context, DeskAppointment a) {
  return showDialog<String>(
    context: context,
    builder: (c) => _CancelDialog(appointment: a),
  );
}

class _CancelDialog extends StatefulWidget {
  const _CancelDialog({required this.appointment});
  final DeskAppointment appointment;
  @override
  State<_CancelDialog> createState() => _CancelDialogState();
}

class _CancelDialogState extends State<_CancelDialog> {
  String? _code;
  final _note = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final a = widget.appointment;
    return Dialog(
      backgroundColor: T.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rXl)),
      insetPadding: const EdgeInsets.all(T.s500),
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(T.s500),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(context.t('إلغاء موعد ${a.patientName}؟', 'Cancel ${a.patientName}’s appointment?'),
              style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text(
            context.t(
                '${a.whatFor} · ${Fmt.dayMonth(a.date, ar)} الساعة ${a.time}. يُتاح الوقت مجددًا. لا يُرسل شيء إلى المريض من هذا العرض.',
                '${a.whatFor} · ${Fmt.dayMonth(a.date, ar)} at ${a.time}. The slot is released. Nothing is sent to the patient from this demo.'),
            style: AppText.bodyS(ar),
          ),
          const SizedBox(height: T.s400),
          Text(context.t('السبب', 'Reason'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s200),
          DropdownButtonFormField<String>(
            initialValue: _code,
            isExpanded: true,
            decoration: _dropdownDecoration(),
            hint: Text(context.t('اختر السبب', 'Choose a reason'), style: AppText.bodyS(ar)),
            items: [
              for (final r in deskCancelReasons)
                DropdownMenuItem(value: r.id, child: Text(ar ? r.ar : r.en, style: AppText.bodyS(ar, T.textPrimary))),
            ],
            onChanged: (v) => setState(() {
              _code = v;
              _error = null;
            }),
          ),
          const SizedBox(height: T.s300),
          AppTextField(
            controller: _note,
            label: context.t('ملاحظة (اختياري)', 'Note (optional)'),
            helper: context.t('ملاحظة إدارية — بدون تفاصيل طبية.', 'Administrative note — no clinical details.'),
            maxLength: ReceptionRepository.textMax,
          ),
          if (_error != null) ...[
            const SizedBox(height: T.s200),
            Text(_error!, style: AppText.bodyS(ar, T.error)),
          ],
          const SizedBox(height: T.s400),
          AppButton(
            label: context.t('إلغاء الموعد', 'Cancel appointment'),
            kind: AppButtonKind.destructive,
            onPressed: () async {
              if (_code == null) {
                setState(() => _error = context.t('اختر سببًا للمتابعة.', 'Choose a reason to continue.'));
                return;
              }
              final r = await context.read<ReceptionRepository>().cancel(
                    a.id,
                    code: _code!,
                    note: _note.text.trim(),
                  );
              if (!r.ok) {
                setState(() => _error = deskErrorText(r.error, ar));
                return;
              }
              if (!context.mounted) return;
              Navigator.pop(
                  context,
                  context.t('تم إلغاء ${a.patientName} · ${a.id}. يراه المريض ضمن «الملغاة».',
                      '${a.patientName} · ${a.id} cancelled. The patient sees it under Cancelled.'));
            },
          ),
          const SizedBox(height: T.s200),
          AppButton(
            label: context.t('الإبقاء على الموعد', 'Keep appointment'),
            kind: AppButtonKind.secondary,
            onPressed: () => Navigator.pop(context),
          ),
        ]),
      ),
    );
  }
}

/// F-12 · reschedule: same doctor, a free time, a reason.
Future<String?> showRescheduleSheet(BuildContext context, DeskAppointment a) {
  return showAppSheet<String>(
    context,
    title: context.t('تغيير موعد الحجز', 'Reschedule appointment'),
    builder: (c) => _RescheduleForm(appointment: a),
  );
}

class _RescheduleForm extends StatefulWidget {
  const _RescheduleForm({required this.appointment});
  final DeskAppointment appointment;
  @override
  State<_RescheduleForm> createState() => _RescheduleFormState();
}

class _RescheduleFormState extends State<_RescheduleForm> {
  late DateTime _date = widget.appointment.date;
  String? _time;
  final _reason = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _reason.dispose();
    super.dispose();
  }

  Future<void> _pickDate() async {
    final now = DateTime.now();
    final picked = await showDatePicker(
      context: context,
      initialDate: _date,
      firstDate: DateTime(now.year, now.month, now.day),
      lastDate: DateTime(now.year, now.month, now.day).add(const Duration(days: 30)),
      helpText: context.t('اختر اليوم الجديد', 'Choose the new day'),
    );
    if (picked != null) {
      setState(() {
        _date = picked;
        _time = null;
        _error = null;
      });
    }
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final a = widget.appointment;
    final repo = context.read<ReceptionRepository>();
    final snapshot = repo.snapshot().data;
    final slots = snapshot.freeSlots(a.doctorId, _date);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('${a.patientName} · ${a.id} · ${a.whatFor}', style: AppText.bodyS(ar)),
      const SizedBox(height: T.s300),
      InkWell(
        onTap: _pickDate,
        child: Container(
          padding: const EdgeInsets.all(T.s300),
          decoration: BoxDecoration(
            color: T.surface,
            borderRadius: BorderRadius.circular(T.rM),
            border: Border.all(color: T.borderInput),
          ),
          child: Row(children: [
            const Icon(Icons.event_outlined, size: 18, color: T.textSecondary),
            const SizedBox(width: T.s200),
            Expanded(child: Text(Fmt.dayLong(_date, ar), style: AppText.bodyM(ar))),
            Text(context.t('تغيير', 'Change'), style: AppText.labelS(ar, T.forest700)),
          ]),
        ),
      ),
      const SizedBox(height: T.s300),
      Text(context.t('الوقت المتاح', 'Free time'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      if (slots.isEmpty)
        Text(context.t('لا يوجد وقت متاح لهذا الطبيب في هذا اليوم.',
            'No free time left for this doctor on that day.'),
            style: AppText.helper(ar))
      else
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [
          for (final t in slots)
            Pill(t, selected: _time == t, onTap: () => setState(() {
                  _time = t;
                  _error = null;
                })),
        ]),
      const SizedBox(height: T.s400),
      AppTextField(
        controller: _reason,
        label: context.t('سبب التغيير (مطلوب)', 'Reason for the change (required)'),
        helper: context.t('مثال: اتصل المريض لتغيير الموعد', 'e.g. patient called to move the visit'),
        maxLength: ReceptionRepository.textMax,
      ),
      if (_error != null) ...[
        const SizedBox(height: T.s200),
        Text(_error!, style: AppText.bodyS(ar, T.error)),
      ],
      const SizedBox(height: T.s400),
      AppButton(
        label: context.t('النقل إلى هذا الموعد', 'Move to this time'),
        onPressed: () async {
          if (_time == null) {
            setState(() => _error = context.t('اختر وقتًا.', 'Choose a time.'));
            return;
          }
          final r = await repo.reschedule(a.id,
              date: _date, time: _time!, reason: _reason.text.trim());
          if (!r.ok) {
            setState(() => _error = deskErrorText(r.error, ar));
            return;
          }
          if (!context.mounted) return;
          Navigator.pop(
              context,
              context.t('تم نقل ${a.patientName} · ${a.id} إلى ${Fmt.dayMonth(_date, ar)} $_time.',
                  '${a.patientName} · ${a.id} moved to ${Fmt.dayMonth(_date, ar)} $_time.'));
        },
      ),
      const SizedBox(height: T.s200),
      Text(
        a.status == DeskStatus.pending
            ? context.t('يبقى الطلب «قيد الانتظار» — أكّده بعد ذلك إذا وافق المريض.',
                'The request keeps its Pending status — confirm it afterwards if the patient agreed.')
            : context.t('تبقى الزيارة مؤكدة في الموعد الجديد.',
                'The visit stays confirmed at the new time.'),
        style: AppText.helper(ar),
      ),
      const SizedBox(height: T.s300),
    ]);
  }
}

/// F-04 → F-09 · register a walk-in on the desk day.
Future<String?> showWalkInSheet(BuildContext context, DeskSnapshot snapshot) {
  return showAppSheet<String>(
    context,
    title: context.t('تسجيل زائر بدون موعد', 'Register walk-in'),
    builder: (c) => _WalkInForm(snapshot: snapshot),
  );
}

class _WalkInForm extends StatefulWidget {
  const _WalkInForm({required this.snapshot});
  final DeskSnapshot snapshot;
  @override
  State<_WalkInForm> createState() => _WalkInFormState();
}

class _WalkInFormState extends State<_WalkInForm> {
  bool _known = true;
  final _query = TextEditingController();
  final _name = TextEditingController();
  final _phone = TextEditingController();
  final _reason = TextEditingController();
  DeskPatient? _patient;
  late String _doctorId = widget.snapshot.doctors.first.id;
  String? _time;
  String? _error;

  @override
  void dispose() {
    _query.dispose();
    _name.dispose();
    _phone.dispose();
    _reason.dispose();
    super.dispose();
  }

  List<DeskPatient> get _matches {
    final needle = _query.text.trim().toLowerCase();
    if (needle.length < 2) return const [];
    return ReceptionDemo.patients
        .where((p) =>
            p.name.toLowerCase().contains(needle) ||
            p.id.toLowerCase().contains(needle) ||
            p.phone.toLowerCase().contains(needle))
        .take(5)
        .toList();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final day = widget.snapshot.deskDay;
    final slots = widget.snapshot.freeSlots(_doctorId, day);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(
        context.t('يوم المكتب: ${Fmt.dayMonth(day, ar)}. الحجز يتم على هذا اليوم.',
            'Desk day: ${Fmt.dayMonth(day, ar)}. The walk-in is booked on this day.'),
        style: AppText.helper(ar),
      ),
      const SizedBox(height: T.s300),
      Row(children: [
        Expanded(
          child: Pill(context.t('مريض مسجل', 'MedMind patient'),
              selected: _known, onTap: () => setState(() => _known = true)),
        ),
        const SizedBox(width: T.s200),
        Expanded(
          child: Pill(context.t('بدون ملف', 'No profile'),
              selected: !_known, onTap: () => setState(() => _known = false)),
        ),
      ]),
      const SizedBox(height: T.s400),
      if (_known) ...[
        if (_patient == null) ...[
          AppTextField(
            controller: _query,
            label: context.t('ابحث بالاسم أو رقم المريض أو الهاتف', 'Find by name, patient ID or phone'),
            helper: context.t('حرفان على الأقل', 'At least 2 characters'),
            onChanged: (_) => setState(() {}),
          ),
          const SizedBox(height: T.s200),
          if (_query.text.trim().length >= 2)
            if (_matches.isEmpty)
              Text(context.t('لم يُعثر على مريض. استخدم «بدون ملف».', 'No patient found. Use “No profile”.'),
                  style: AppText.helper(ar))
            else
              for (final p in _matches)
                InkWell(
                  onTap: () => setState(() {
                    _patient = p;
                    _error = null;
                  }),
                  child: Padding(
                    padding: const EdgeInsets.symmetric(vertical: T.s200),
                    child: Row(children: [
                      const Icon(Icons.person_outline, size: 18, color: T.textTertiary),
                      const SizedBox(width: T.s200),
                      Expanded(child: Text('${p.name} · ${p.id}', style: AppText.bodyS(ar, T.textPrimary))),
                      Text(p.phone, style: AppText.helper(ar)),
                    ]),
                  ),
                ),
        ] else
          Container(
            padding: const EdgeInsets.all(T.s300),
            decoration: BoxDecoration(
              color: T.forest50,
              borderRadius: BorderRadius.circular(T.rM),
            ),
            child: Row(children: [
              Expanded(
                child: Text('${_patient!.name} · ${_patient!.id} · ${_patient!.phone}',
                    style: AppText.bodyS(ar, T.textPrimary)),
              ),
              MiniButton(context.t('تغيير', 'Change'), onTap: () => setState(() => _patient = null)),
            ]),
          ),
      ] else ...[
        AppTextField(controller: _name, label: context.t('اسم المريض', 'Patient name')),
        const SizedBox(height: T.s300),
        AppTextField(
          controller: _phone,
          label: context.t('الهاتف (اختياري)', 'Phone (optional)'),
          keyboardType: TextInputType.phone,
        ),
      ],
      const SizedBox(height: T.s400),
      Text(context.t('الطبيب', 'Doctor'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      DropdownButtonFormField<String>(
        initialValue: _doctorId,
        isExpanded: true,
        decoration: _dropdownDecoration(),
        items: [
          for (final d in widget.snapshot.doctors)
            DropdownMenuItem(
                value: d.id,
                child: Text('${d.name} · ${d.specialty}', style: AppText.bodyS(ar, T.textPrimary))),
        ],
        onChanged: (v) => setState(() {
          _doctorId = v ?? _doctorId;
          _time = null;
        }),
      ),
      const SizedBox(height: T.s300),
      Text(context.t('وقت متاح في يوم المكتب', 'Free time on the desk day'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      if (slots.isEmpty)
        Text(context.t('لا يوجد وقت متاح لهذا الطبيب.', 'No free time left for this doctor.'),
            style: AppText.helper(ar))
      else
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [
          for (final t in slots)
            Pill(t, selected: _time == t, onTap: () => setState(() {
                  _time = t;
                  _error = null;
                })),
        ]),
      const SizedBox(height: T.s400),
      AppTextField(
        controller: _reason,
        label: context.t('سبب الزيارة (اختياري)', 'Reason for visit (optional)'),
      ),
      if (_error != null) ...[
        const SizedBox(height: T.s200),
        Text(_error!, style: AppText.bodyS(ar, T.error)),
      ],
      const SizedBox(height: T.s400),
      AppButton(
        label: context.t('حجز الزائر', 'Book walk-in'),
        onPressed: () async {
          if (_known && _patient == null) {
            setState(() => _error = context.t('اختر مريضًا أو أدخل اسمًا.', 'Choose a patient or enter a name.'));
            return;
          }
          if (!_known && _name.text.trim().isEmpty) {
            setState(() => _error = context.t('اختر مريضًا أو أدخل اسمًا.', 'Choose a patient or enter a name.'));
            return;
          }
          if (_time == null) {
            setState(() => _error = context.t('اختر وقتًا.', 'Choose a time.'));
            return;
          }
          final r = await context.read<ReceptionRepository>().registerWalkIn(
                patientId: _known ? _patient!.id : '',
                patientName: _known ? _patient!.name : _name.text,
                patientPhone: _known ? _patient!.phone : _phone.text,
                doctorId: _doctorId,
                date: day,
                time: _time!,
                reason: _reason.text,
              );
          if (!r.ok) {
            setState(() => _error = deskErrorText(r.error, ar));
            return;
          }
          if (!context.mounted) return;
          final rec = r.record!;
          Navigator.pop(
              context,
              context.t('تم حجز الزائر: ${rec.patientName} · ${rec.time} · المرجع ${rec.id}. اقرأ المرجع للمريض.',
                  'Walk-in booked: ${rec.patientName} · ${rec.time} · reference ${rec.id}. Read the reference to the patient.'));
        },
      ),
      const SizedBox(height: T.s200),
      Text(
        context.t('إنشاء ملف مريض جديد من المكتب غير متاح — تُحفظ الزيارة باسم أدخلته أنت.',
            'Creating a patient profile at the desk is not available — the visit is saved under the name you type.'),
        style: AppText.helper(ar),
      ),
      const SizedBox(height: T.s300),
    ]);
  }
}

/// Escalations: assign to me, then resolve with a note for the patient.
Future<String?> showResolveDialog(BuildContext context, DeskEscalation e) {
  return showDialog<String>(
    context: context,
    builder: (c) => _ResolveDialog(escalation: e),
  );
}

class _ResolveDialog extends StatefulWidget {
  const _ResolveDialog({required this.escalation});
  final DeskEscalation escalation;
  @override
  State<_ResolveDialog> createState() => _ResolveDialogState();
}

class _ResolveDialogState extends State<_ResolveDialog> {
  final _note = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _note.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final e = widget.escalation;
    return Dialog(
      backgroundColor: T.surface,
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rXl)),
      insetPadding: const EdgeInsets.all(T.s500),
      child: SingleChildScrollView(
        padding: const EdgeInsets.all(T.s500),
        child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(context.t('حل ${e.ref}', 'Resolve ${e.ref}'), style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text('${e.patientName} · ${escTopicLabel(e.topic, ar)}', style: AppText.bodyS(ar)),
          const SizedBox(height: T.s400),
          AppTextField(
            controller: _note,
            label: context.t('ملاحظة للمريض', 'Note for the patient'),
            helper: context.t(
                'تظهر للمريض مع حالة «تم الحل». لا تكتب تفاصيل سريرية. الحل لا يغيّر أي موعد.',
                'Shown to the patient with the Resolved status. No clinical details. Resolving does not change any appointment.'),
            maxLength: ReceptionRepository.noteMax,
          ),
          if (_error != null) ...[
            const SizedBox(height: T.s200),
            Text(_error!, style: AppText.bodyS(ar, T.error)),
          ],
          const SizedBox(height: T.s400),
          AppButton(
            label: context.t('حل الطلب', 'Resolve request'),
            onPressed: () async {
              final r = await context
                  .read<ReceptionRepository>()
                  .resolveEscalation(e.ref, note: _note.text.trim());
              if (!r.ok) {
                setState(() => _error = deskErrorText(r.error, ar));
                return;
              }
              if (!context.mounted) return;
              Navigator.pop(
                  context,
                  context.t('تم حل ${e.ref}. يرى المريض الحالة وملاحظتك.',
                      '${e.ref} resolved. The patient sees the status and your note.'));
            },
          ),
          const SizedBox(height: T.s200),
          AppButton(
            label: context.t('إلغاء', 'Cancel'),
            kind: AppButtonKind.secondary,
            onPressed: () => Navigator.pop(context),
          ),
        ]),
      ),
    );
  }
}

InputDecoration _dropdownDecoration() => InputDecoration(
      filled: true,
      fillColor: T.surface,
      contentPadding: const EdgeInsets.symmetric(horizontal: T.s300, vertical: T.s200),
      enabledBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(T.rM),
        borderSide: const BorderSide(color: T.borderInput),
      ),
      focusedBorder: OutlineInputBorder(
        borderRadius: BorderRadius.circular(T.rM),
        borderSide: const BorderSide(color: T.focusRing, width: 2),
      ),
    );
