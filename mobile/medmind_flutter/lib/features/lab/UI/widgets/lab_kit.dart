import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/lab_models.dart';

/// Wording and tone for the laboratory's three separate statuses.
StatusPill labApptPill(BuildContext c, LabApptStatus s) {
  switch (s) {
    case LabApptStatus.pending:
      return StatusPill(labApptStatusLabel(s, c.isAr), tone: Tone.warning);
    case LabApptStatus.confirmed:
      return StatusPill(labApptStatusLabel(s, c.isAr), tone: Tone.info);
    case LabApptStatus.checkedIn:
      return StatusPill(labApptStatusLabel(s, c.isAr), tone: Tone.accent);
    case LabApptStatus.completed:
      return StatusPill(labApptStatusLabel(s, c.isAr), tone: Tone.success);
    case LabApptStatus.cancelled:
      return StatusPill(labApptStatusLabel(s, c.isAr), tone: Tone.neutral);
  }
}

StatusPill specimenPill(BuildContext c, SpecimenStatus s) {
  switch (s) {
    case SpecimenStatus.awaiting:
      return StatusPill(specimenStatusLabel(s, c.isAr), tone: Tone.neutral);
    case SpecimenStatus.collected:
      return StatusPill(specimenStatusLabel(s, c.isAr), tone: Tone.info);
    case SpecimenStatus.inProgress:
      return StatusPill(specimenStatusLabel(s, c.isAr), tone: Tone.accent);
    case SpecimenStatus.resulted:
      return StatusPill(specimenStatusLabel(s, c.isAr), tone: Tone.success);
  }
}

StatusPill reportPill(BuildContext c, LabReportStatus s) {
  switch (s) {
    case LabReportStatus.draft:
      return StatusPill(labReportStatusLabel(s, c.isAr), tone: Tone.warning);
    case LabReportStatus.underReview:
      return StatusPill(labReportStatusLabel(s, c.isAr), tone: Tone.info);
    case LabReportStatus.reviewed:
      return StatusPill(labReportStatusLabel(s, c.isAr), tone: Tone.accent);
    case LabReportStatus.released:
      return StatusPill(labReportStatusLabel(s, c.isAr), tone: Tone.success);
  }
}

/// One lab booking in a list.
class LabBookingCard extends StatelessWidget {
  const LabBookingCard({
    super.key,
    required this.booking,
    this.actions = const [],
    this.onTap,
  });

  final LabBooking booking;
  final List<Widget> actions;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final b = booking;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Container(
              width: 58,
              padding: const EdgeInsets.symmetric(vertical: T.s200),
              decoration: BoxDecoration(
                  color: T.lime150, borderRadius: BorderRadius.circular(T.rM)),
              child: Center(
                child: Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text(b.time, style: AppText.value()),
                ),
              ),
            ),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(b.patientName,
                    style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
                const SizedBox(height: 2),
                Text('${b.testName} · ${Fmt.dayMonth(b.date, ar)}',
                    style: AppText.bodyS(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
                const SizedBox(height: 2),
                Text('${b.id} · ${b.branch}',
                    style: AppText.helper(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
              ]),
            ),
          ]),
          const SizedBox(height: T.s300),
          Wrap(spacing: T.s200, runSpacing: T.s200, children: [
            labApptPill(context, b.status),
            specimenPill(context, b.specimenStatus),
            if ((b.specimen?.barcode ?? '').isNotEmpty)
              StatusPill(b.specimen!.barcode, tone: Tone.neutral),
          ]),
          if (actions.isNotEmpty) ...[
            const SizedBox(height: T.s300),
            Wrap(spacing: T.s200, runSpacing: T.s200, children: actions),
          ],
        ]),
      ),
    );
  }
}

/// One result in the report queue.
class LabReportCard extends StatelessWidget {
  const LabReportCard({super.key, required this.result, this.onTap});
  final LabResult result;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final r = result;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(r.testName, style: AppText.heading(ar)),
                const SizedBox(height: 2),
                Text('${r.patientName} · ${r.patientId}', style: AppText.bodyS(ar)),
                const SizedBox(height: 2),
                Text('${r.id} · ${r.encounter}', style: AppText.helper(ar)),
              ]),
            ),
            const SizedBox(width: T.s200),
            reportPill(context, r.status),
          ]),
          if (r.returnedReason != null && r.returnedReason!.isNotEmpty) ...[
            const SizedBox(height: T.s200),
            Text(
              context.t('أعيدت للتصحيح: ${r.returnedReason}',
                  'Returned for correction: ${r.returnedReason}'),
              style: AppText.helper(ar, T.warning),
            ),
          ],
        ]),
      ),
    );
  }
}

/// Draft → Under Review → Reviewed → Released, with the current step marked.
class ReportStepper extends StatelessWidget {
  const ReportStepper({super.key, required this.status});
  final LabReportStatus status;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    const steps = LabReportStatus.values;
    final at = steps.indexOf(status);
    return Wrap(spacing: T.s200, runSpacing: T.s200, children: [
      for (var i = 0; i < steps.length; i++)
        Opacity(
          opacity: i > at ? .55 : 1,
          child: Container(
            padding: const EdgeInsets.symmetric(horizontal: T.s200, vertical: 4),
            decoration: BoxDecoration(
              color: i == at ? T.forest50 : T.lime150,
              borderRadius: BorderRadius.circular(T.rS),
              border: Border.all(color: i == at ? T.forest700 : Colors.transparent),
            ),
            child: Text(
              '${i + 1}. ${labReportStatusLabel(steps[i], ar)}',
              style: AppText.labelS(ar, i == at ? T.forest800 : T.textSecondary)
                  .copyWith(fontWeight: i == at ? FontWeight.w700 : FontWeight.w500),
            ),
          ),
        ),
    ]);
  }
}

/// The result values table, exactly as entered.
class ResultValues extends StatelessWidget {
  const ResultValues({super.key, required this.rows, this.empty});
  final List<AnalyteRow> rows;
  final String? empty;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    if (rows.isEmpty) {
      return Text(empty ?? context.t('لا توجد قيم بعد.', 'No result values yet.'),
          style: AppText.helper(ar));
    }
    return AppCard(
      padding: const EdgeInsets.symmetric(vertical: T.s200, horizontal: T.s300),
      child: Column(children: [
        for (var i = 0; i < rows.length; i++) ...[
          if (i > 0) const Divider(height: 1, color: T.borderSubtle),
          Padding(
            padding: const EdgeInsets.symmetric(vertical: T.s200),
            child: Row(children: [
              Expanded(
                flex: 4,
                child: Text(rows[i].test, style: AppText.bodyS(ar, T.textPrimary)),
              ),
              Expanded(
                flex: 3,
                child: Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text(
                    [rows[i].value, rows[i].unit].where((e) => e.isNotEmpty).join(' '),
                    style: AppText.value().copyWith(fontSize: 13),
                    maxLines: 1,
                    overflow: TextOverflow.ellipsis,
                  ),
                ),
              ),
              Expanded(
                flex: 3,
                child: Directionality(
                  textDirection: TextDirection.ltr,
                  child: Text(rows[i].range,
                      style: AppText.unit(),
                      maxLines: 1,
                      overflow: TextOverflow.ellipsis),
                ),
              ),
              if (rows[i].flag.isNotEmpty)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                    color: rows[i].flag == 'N' ? T.successBg : T.warningBg,
                    borderRadius: BorderRadius.circular(4),
                  ),
                  child: Text(rows[i].flag,
                      style: AppText.labelS(
                          ar, rows[i].flag == 'N' ? T.success : T.warning)),
                ),
            ]),
          ),
        ],
      ]),
    );
  }
}
