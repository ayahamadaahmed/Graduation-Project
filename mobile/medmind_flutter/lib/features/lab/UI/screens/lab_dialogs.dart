import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';
import '../widgets/lab_kit.dart';

/// L-05 · collect the specimen. Barcode and type are required; the collection
/// time is recorded automatically.
Future<String?> showCollectSheet(BuildContext context, LabBooking booking) {
  return showAppSheet<String>(
    context,
    title: context.t('سحب العينة', 'Collect specimen'),
    builder: (c) => _CollectForm(booking: booking),
  );
}

class _CollectForm extends StatefulWidget {
  const _CollectForm({required this.booking});
  final LabBooking booking;
  @override
  State<_CollectForm> createState() => _CollectFormState();
}

class _CollectFormState extends State<_CollectForm> {
  String _type = '';
  final _barcode = TextEditingController();
  String? _error;

  @override
  void dispose() {
    _barcode.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final b = widget.booking;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text('${b.patientName} · ${b.patientId} · ${b.testName}', style: AppText.bodyS(ar)),
      const SizedBox(height: T.s400),
      Text(context.t('نوع العينة', 'Specimen type'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      DropdownButtonFormField<String>(
        initialValue: _type.isEmpty ? null : _type,
        isExpanded: true,
        decoration: InputDecoration(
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
        ),
        hint: Text(context.t('اختر النوع', 'Choose a type'), style: AppText.bodyS(ar)),
        items: [
          for (final t in specimenTypes)
            DropdownMenuItem(
                value: t.id, child: Text(ar ? t.ar : t.en, style: AppText.bodyS(ar, T.textPrimary))),
        ],
        onChanged: (v) => setState(() {
          _type = v ?? '';
          _error = null;
        }),
      ),
      const SizedBox(height: T.s400),
      AppTextField(
        controller: _barcode,
        label: context.t('الباركود', 'Barcode'),
        helper: context.t(
            'مطلوب للسحب (L-05). المسح الضوئي غير متاح في هذا الإصدار — اكتب رقم الملصق.',
            'Required to collect (L-05). Scanning is not simulated in this build — type the label number.'),
        onChanged: (_) => setState(() => _error = null),
      ),
      const SizedBox(height: T.s200),
      Text(context.t('وقت السحب: الآن (يُسجل تلقائيًا).', 'Collected at: now (recorded automatically).'),
          style: AppText.helper(ar)),
      if (_error != null) ...[
        const SizedBox(height: T.s200),
        Text(_error!, style: AppText.bodyS(ar, T.error)),
      ],
      const SizedBox(height: T.s400),
      AppButton(
        label: context.t('تسجيل السحب', 'Record collection'),
        onPressed: () async {
          final r = await context
              .read<LabRepository>()
              .collect(b.id, barcode: _barcode.text, type: _type);
          if (!r.ok) {
            setState(() => _error = labErrorText(r.error, ar));
            return;
          }
          if (!context.mounted) return;
          Navigator.pop(
              context,
              context.t(
                  'تم سحب عينة ${b.id} · الباركود ${r.booking!.specimen!.barcode}. التالي: إدخال النتائج.',
                  'Specimen collected for ${b.id} · barcode ${r.booking!.specimen!.barcode}. Next: enter the results.'));
        },
      ),
      const SizedBox(height: T.s200),
      AppButton(
        label: context.t('إلغاء', 'Cancel'),
        kind: AppButtonKind.secondary,
        onPressed: () => Navigator.pop(context),
      ),
      const SizedBox(height: T.s300),
    ]);
  }
}

/// The booking's administrative and specimen detail, plus the actions this
/// step allows. The buttons close the sheet and hand back to the screen.
Future<void> showLabBookingDetails(
  BuildContext context,
  LabBooking b, {
  required LabSnapshot snapshot,
  required void Function(String message, bool ok) onResult,
  required VoidCallback onChanged,
  required VoidCallback onEnterResults,
  required VoidCallback onOpenResult,
}) {
  return showAppSheet<void>(
    context,
    title: context.t('حجز تحاليل ${b.id}', 'Lab booking ${b.id}'),
    builder: (c) {
      final ar = c.isAr;
      final report = snapshot.activeResultFor(b.id);
      final sp = b.specimenStatus;
      return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [
          labApptPill(c, b.status),
          specimenPill(c, sp),
        ]),
        const SizedBox(height: T.s300),
        KvBlock(c.t('المريض', 'Patient'), '${b.patientName} · ${b.patientId}'),
        KvBlock(c.t('التحليل', 'Test'), b.testName),
        KvBlock(c.t('الفرع', 'Branch'), b.branch),
        KvBlock(c.t('الموعد', 'Time'), '${Fmt.dayMonth(b.date, ar)} · ${b.time}'),
        KvBlock(c.t('المرجع · الزيارة', 'Reference · encounter'), '${b.id} · ${b.encounter}', mono: true),
        KvBlock(c.t('الطبيب', 'Doctor'),
            c.t('لا يوجد — حجوزات المعمل بلا طبيب', 'None — lab bookings have no doctor')),
        KvBlock(c.t('حالة العينة', 'Specimen status'),
            '${specimenStatusLabel(sp, ar)}${(b.specimen?.barcode ?? '').isEmpty ? '' : ' · ${b.specimen!.barcode}'}'),
        if (b.specimen?.collectedAt != null)
          KvBlock(c.t('وقت السحب', 'Collected at'),
              '${Fmt.dayMonth(b.specimen!.collectedAt!, ar)} · ${_hm(b.specimen!.collectedAt!)}'),
        if ((b.specimen?.history ?? const []).isNotEmpty) ...[
          const SizedBox(height: T.s300),
          Text(c.t('سجل العينة', 'Specimen history'), style: AppText.labelM(ar)),
          const SizedBox(height: T.s200),
          for (final h in b.specimen!.history)
            Padding(
              padding: const EdgeInsets.only(bottom: 6),
              child: Text(
                '${specimenStatusLabel(h.status, ar)} · ${Fmt.dayMonth(h.at, ar)} ${_hm(h.at)} · ${h.by}'
                '${h.note == null ? '' : ' — ${h.note}'}',
                style: AppText.helper(ar),
              ),
            ),
        ],
        const SizedBox(height: T.s400),
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [
          if (b.status == LabApptStatus.checkedIn && sp == SpecimenStatus.awaiting)
            MiniButton(c.t('سحب العينة', 'Collect specimen'),
                kind: MiniButtonKind.primary,
                onTap: () async {
                  Navigator.pop(c);
                  final msg = await showCollectSheet(context, b);
                  if (msg != null) {
                    onResult(msg, true);
                    onChanged();
                  }
                }),
          if (sp == SpecimenStatus.collected && report == null)
            MiniButton(c.t('بدء التحليل', 'Start processing'), onTap: () {
              Navigator.pop(c);
              startLabProcessing(context, b, onResult, onChanged);
            }),
          if ((sp == SpecimenStatus.collected || sp == SpecimenStatus.inProgress) && report == null)
            MiniButton(c.t('إدخال النتائج', 'Enter results'),
                kind: MiniButtonKind.primary,
                onTap: () {
                  Navigator.pop(c);
                  onEnterResults();
                }),
          if (report != null)
            MiniButton(c.t('فتح النتيجة', 'Open result'), onTap: () {
              Navigator.pop(c);
              onOpenResult();
            }),
          MiniButton(c.t('إغلاق', 'Close'), onTap: () => Navigator.pop(c)),
        ]),
        if (b.status == LabApptStatus.confirmed)
          Padding(
            padding: const EdgeInsets.only(top: T.s300),
            child: Text(c.t('بانتظار تسجيل الحضور في الاستقبال.',
                'Waiting for check-in at the front desk.'),
                style: AppText.helper(ar)),
          ),
        if (b.status == LabApptStatus.pending)
          Padding(
            padding: const EdgeInsets.only(top: T.s300),
            child: Text(c.t('طلب · يؤكده مكتب الاستقبال.', 'Request · the front desk confirms it.'),
                style: AppText.helper(ar)),
          ),
        const SizedBox(height: T.s300),
      ]);
    },
  );
}

/// Start processing from inside the sheet: the caller supplies the repository
/// work so the screen and the sheet behave the same way.
Future<void> startLabProcessing(
  BuildContext context,
  LabBooking b,
  void Function(String message, bool ok) onResult,
  VoidCallback onChanged,
) async {
  final ar = context.isAr;
  final r = await context.read<LabRepository>().startProcessing(b.id);
  if (!context.mounted) return;
  if (!r.ok) {
    onResult(labErrorText(r.error, ar), false);
    return;
  }
  onResult(context.t('بدأ تحليل ${b.id}.', 'Processing started for ${b.id}.'), true);
  onChanged();
}

String _hm(DateTime d) =>
    '${d.hour.toString().padLeft(2, '0')}:${d.minute.toString().padLeft(2, '0')}';
