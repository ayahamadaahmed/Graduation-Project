import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/reception_models.dart';

/// Wording and tone for the two statuses the desk shows. Colour is never the
/// only signal: every pill carries the word too.
StatusPill deskStatusPill(BuildContext c, DeskStatus status) {
  switch (status) {
    case DeskStatus.pending:
      return StatusPill(deskStatusLabel(status, c.isAr), tone: Tone.warning);
    case DeskStatus.confirmed:
      return StatusPill(deskStatusLabel(status, c.isAr), tone: Tone.info);
    case DeskStatus.checkedIn:
      return StatusPill(deskStatusLabel(status, c.isAr), tone: Tone.accent);
    case DeskStatus.completed:
      return StatusPill(deskStatusLabel(status, c.isAr), tone: Tone.success);
    case DeskStatus.cancelled:
      return StatusPill(deskStatusLabel(status, c.isAr), tone: Tone.neutral);
  }
}

StatusPill escStatusPill(BuildContext c, EscStatus status) {
  switch (status) {
    case EscStatus.open:
      return StatusPill(escStatusLabel(status, c.isAr), tone: Tone.warning);
    case EscStatus.assigned:
      return StatusPill(escStatusLabel(status, c.isAr), tone: Tone.info);
    case EscStatus.resolved:
      return StatusPill(escStatusLabel(status, c.isAr), tone: Tone.success);
  }
}

/// The time chip the desk reads first on every row.
class DeskTimeChip extends StatelessWidget {
  const DeskTimeChip(this.time, {super.key});
  final String time;
  @override
  Widget build(BuildContext context) => Container(
        width: 58,
        padding: const EdgeInsets.symmetric(vertical: T.s200),
        decoration: BoxDecoration(
            color: T.lime150, borderRadius: BorderRadius.circular(T.rM)),
        child: Center(
          child: Directionality(
            textDirection: TextDirection.ltr,
            child: Text(time, style: AppText.value()),
          ),
        ),
      );
}

/// One booking on the desk board.
class DeskAppointmentCard extends StatelessWidget {
  const DeskAppointmentCard({
    super.key,
    required this.appointment,
    this.actions = const [],
    this.onTap,
    this.showDate = false,
  });

  final DeskAppointment appointment;
  final List<Widget> actions;
  final VoidCallback? onTap;

  /// The requests queue spans dates, so it shows the day inside the row.
  final bool showDate;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final a = appointment;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            DeskTimeChip(a.time),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(
                    child: Text(a.patientName,
                        style: AppText.heading(ar),
                        maxLines: 1,
                        overflow: TextOverflow.ellipsis),
                  ),
                  const SizedBox(width: T.s200),
                  deskStatusPill(context, a.status),
                ]),
                const SizedBox(height: 2),
                Text(
                  showDate
                      ? '${Fmt.dayMonth(a.date, ar)} · ${a.whatFor}'
                      : a.whatFor,
                  style: AppText.bodyS(ar),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                const SizedBox(height: 2),
                Text(
                  [a.encounter, a.branch].where((e) => e.isNotEmpty).join(' · '),
                  style: AppText.helper(ar),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
                if (a.fromPatientApp || a.walkIn) ...[
                  const SizedBox(height: T.s200),
                  Wrap(spacing: T.s200, runSpacing: 4, children: [
                    if (a.fromPatientApp)
                      _Tag(ar ? 'من تطبيق المريض' : 'Patient app'),
                    if (a.walkIn) _Tag(ar ? 'بدون موعد' : 'Walk-in'),
                    if (a.online) _Tag(ar ? 'عن بُعد' : 'Online'),
                  ]),
                ],
              ]),
            ),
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

class _Tag extends StatelessWidget {
  const _Tag(this.label);
  final String label;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
      decoration: BoxDecoration(
          color: T.lime150, borderRadius: BorderRadius.circular(4)),
      child: Text(label, style: AppText.labelS(ar, T.textSecondary)),
    );
  }
}

/// One escalation in the desk queue.
class EscalationCard extends StatelessWidget {
  const EscalationCard({
    super.key,
    required this.escalation,
    this.actions = const [],
    this.onTap,
  });

  final DeskEscalation escalation;
  final List<Widget> actions;
  final VoidCallback? onTap;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final e = escalation;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(escTopicLabel(e.topic, ar), style: AppText.heading(ar)),
                const SizedBox(height: 2),
                Text('${e.patientName} · ${e.ref}', style: AppText.bodyS(ar)),
              ]),
            ),
            const SizedBox(width: T.s200),
            escStatusPill(context, e.status),
          ]),
          const SizedBox(height: T.s200),
          Text(e.note, style: AppText.bodyS(ar)),
          const SizedBox(height: T.s200),
          Text(
            [
              Fmt.dayMonth(e.receivedAt, ar),
              Fmt.hm('${e.receivedAt.hour.toString().padLeft(2, '0')}:${e.receivedAt.minute.toString().padLeft(2, '0')}'),
              if (e.assignee != null) e.assignee!,
            ].join(' · '),
            style: AppText.helper(ar),
          ),
          if (actions.isNotEmpty) ...[
            const SizedBox(height: T.s300),
            Wrap(spacing: T.s200, runSpacing: T.s200, children: actions),
          ],
        ]),
      ),
    );
  }
}

/// The horizontal day switcher above the board.
class DeskDayBar extends StatelessWidget {
  const DeskDayBar({
    super.key,
    required this.day,
    required this.onChanged,
    this.today,
  });

  final DateTime day;
  final ValueChanged<DateTime> onChanged;
  final DateTime? today;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final rtl = Directionality.of(context) == TextDirection.rtl;
    final isToday = today != null && Fmt.iso(today!) == Fmt.iso(day);
    return Row(children: [
      RoundIconButton(rtl ? Icons.chevron_right : Icons.chevron_left,
          label: context.t('اليوم السابق', 'Previous day'),
          onTap: () => onChanged(day.subtract(const Duration(days: 1)))),
      Expanded(
        child: Column(children: [
          Text(Fmt.dayLong(day, ar), style: AppText.labelM(ar)),
          if (isToday)
            Text(context.t('اليوم', 'today'), style: AppText.helper(ar)),
        ]),
      ),
      RoundIconButton(rtl ? Icons.chevron_left : Icons.chevron_right,
          label: context.t('اليوم التالي', 'Next day'),
          onTap: () => onChanged(day.add(const Duration(days: 1)))),
    ]);
  }
}
