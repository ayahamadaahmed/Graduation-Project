import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../data/discovery_models.dart';

/// Horizontal day strip. Days without slots are dimmed and not tappable.
class DayStrip extends StatelessWidget {
  const DayStrip({super.key, required this.days, required this.available, required this.selected, required this.onPick, this.onDark = false});
  final List<DateTime> days;
  final Set<String> available;
  final DateTime? selected;
  final ValueChanged<DateTime> onPick;
  final bool onDark;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return SizedBox(
      height: 72,
      child: ListView.separated(
        scrollDirection: Axis.horizontal,
        itemCount: days.length,
        separatorBuilder: (_, __) => const SizedBox(width: T.s200),
        itemBuilder: (c, i) {
          final d = days[i];
          final has = available.contains(Fmt.iso(d));
          final sel = selected != null && Fmt.iso(selected!) == Fmt.iso(d);
          final bg = sel ? (onDark ? T.terra300 : T.forest700) : (onDark ? Colors.white.withValues(alpha: .08) : T.surface);
          final fg = sel ? (onDark ? T.forest950 : Colors.white) : (has ? (onDark ? T.textOnFocusPrimary : T.textPrimary) : (onDark ? T.textOnFocusSecondary.withValues(alpha: .5) : T.textDisabled));
          return Semantics(
            button: has,
            selected: sel,
            child: InkWell(
              borderRadius: BorderRadius.circular(T.rM),
              onTap: has ? () => onPick(d) : null,
              child: Container(
                width: 52,
                decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(T.rM), border: onDark ? null : Border.all(color: T.borderSubtle)),
                child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                  Text(Fmt.weekday(d, ar), style: AppText.labelS(ar, fg)),
                  Text('${d.day}', style: AppText.heading(ar, fg)),
                  Container(width: 4, height: 4, decoration: BoxDecoration(color: has ? (sel && onDark ? T.forest950 : T.terra500) : Colors.transparent, shape: BoxShape.circle)),
                ]),
              ),
            ),
          );
        },
      ),
    );
  }
}

/// Morning / afternoon / evening groups of time chips (Plex Mono, LTR).
class TimeGroups extends StatelessWidget {
  const TimeGroups({super.key, required this.slots, required this.selected, required this.onPick, this.single = false});
  final List<Slot> slots;
  final Slot? selected;
  final ValueChanged<Slot> onPick;

  /// Compact (used by the doctor profile card): morning only.
  final bool single;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final names = [(context.t('صباحًا', 'Morning'), Icons.wb_sunny_outlined, '00:00', '12:00'), (context.t('ظهرًا', 'Afternoon'), Icons.wb_twilight, '12:00', '17:00'), (context.t('مساءً', 'Evening'), Icons.nightlight_outlined, '17:00', '24:00')];
    final out = <Widget>[];
    for (var p = 0; p < 3; p++) {
      final list = slots.where((s) => s.part == p).toList();
      if (list.isEmpty || (single && p > 0 && out.isNotEmpty)) continue;
      out.add(Padding(
        padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
        child: Row(children: [
          Icon(names[p].$2, size: 18, color: T.textSecondary),
          const SizedBox(width: T.s200),
          Text(names[p].$1, style: AppText.labelM(ar)),
          const SizedBox(width: T.s200),
          const Expanded(child: Divider(color: T.borderSubtle)),
          const SizedBox(width: T.s200),
          Directionality(textDirection: TextDirection.ltr, child: Text('${names[p].$3 == '00:00' ? list.first.start : names[p].$3}–${names[p].$4}', style: AppText.unit())),
        ]),
      ));
      out.add(Wrap(spacing: T.s200, runSpacing: T.s200, children: [for (final s in list) TimeChip(slot: s, selected: selected?.id == s.id, onTap: () => onPick(s))]));
    }
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: out);
  }
}

class TimeChip extends StatelessWidget {
  const TimeChip({super.key, required this.slot, required this.selected, required this.onTap});
  final Slot slot;
  final bool selected;
  final VoidCallback onTap;
  @override
  Widget build(BuildContext context) => Semantics(
        button: true,
        selected: selected,
        label: slot.start,
        child: InkWell(
          borderRadius: BorderRadius.circular(T.rM),
          onTap: onTap,
          child: AnimatedContainer(
            duration: T.dQuick,
            width: 76,
            height: 44,
            alignment: Alignment.center,
            decoration: BoxDecoration(
              color: selected ? T.forest700 : T.surface,
              borderRadius: BorderRadius.circular(T.rM),
              border: Border.all(color: selected ? T.forest700 : T.borderInput),
              boxShadow: selected ? [BoxShadow(color: T.forest500.withValues(alpha: .3), blurRadius: 0, spreadRadius: 3)] : null,
            ),
            child: Directionality(textDirection: TextDirection.ltr, child: Text(slot.start, style: AppText.value(selected ? Colors.white : T.textPrimary))),
          ),
        ),
      );
}
