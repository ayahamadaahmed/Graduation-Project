import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../booking/data/appointment_models.dart';
import '../../../booking/UI/screens/booking_flow.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../../state/slot_picker_cubit.dart';
import '../widgets/slot_widgets.dart';

/// P-20 Slot picker (doctor) and P-20-lab (laboratory, branch level).
class SlotPickerScreen extends StatelessWidget {
  const SlotPickerScreen({super.key, this.doctor, this.service, this.lab, this.test, this.branches = const []});
  final Doctor? doctor;
  final ServiceItem? service;
  final Provider? lab;
  final LabTest? test;
  final List<Branch> branches;

  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (c) => SlotPickerCubit(c.read<DiscoveryRepository>(), doctorId: doctor?.id, providerId: lab?.id),
      child: _View(doctor: doctor, service: service, lab: lab, test: test),
    );
  }
}

class _View extends StatelessWidget {
  const _View({this.doctor, this.service, this.lab, this.test});
  final Doctor? doctor;
  final ServiceItem? service;
  final Provider? lab;
  final LabTest? test;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final title = doctor != null ? context.t('اختر موعدًا', 'Choose a time') : context.t('اختر الموعد', 'Choose a time');
    final sub = doctor != null ? '${doctor!.name(ar)} · ${(service?.name(ar) ?? context.t('كشف', 'Consultation'))} · ${Fmt.minutes(service?.minutes ?? 15, ar)}' : '${test?.name(ar) ?? ''} · ${lab?.name ?? ''}';
    return BlocBuilder<SlotPickerCubit, SlotPickerState>(builder: (context, s) {
      final cubit = context.read<SlotPickerCubit>();
      final now = DateTime.now();
      final today = DateTime(now.year, now.month, now.day);
      final days = [for (var i = 0; i < 14; i++) today.add(Duration(days: i))];
      final avail = s.byDay.keys.toSet();
      return PageFrame(
        fullBleedTop: true,
        bottom: s.selected == null
            ? Row(children: [Expanded(child: Text(context.t('اختر وقتًا للمتابعة', 'Pick a time to continue'), style: AppText.bodyS(ar))), const SizedBox(width: T.s300), SizedBox(width: 140, child: AppButton(label: context.t('متابعة', 'Continue'), onPressed: null))])
            : Row(children: [
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
                  Text(context.t('الموعد المختار', 'Selected'), style: AppText.helper(ar)),
                  Text('${Fmt.dayLong(s.selected!.date, ar)} · ${s.selected!.start}', style: AppText.heading(ar)),
                ])),
                const SizedBox(width: T.s300),
                SizedBox(width: 140, child: AppButton(label: context.t('متابعة', 'Continue'), onPressed: () => _continue(context, s.selected!))),
              ]),
        child: Column(children: [
          ForestHeader(
            child: Column(children: [
              AppTopBar(title: title, subtitle: sub, onDark: true),
              if (s.branches.length > 1)
                Padding(
                  padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s200),
                  child: Container(
                    padding: const EdgeInsets.symmetric(horizontal: T.s300),
                    decoration: BoxDecoration(color: Colors.white.withValues(alpha: .1), borderRadius: BorderRadius.circular(T.rM), border: Border.all(color: Colors.white.withValues(alpha: .18))),
                    child: DropdownButton<String>(
                      isExpanded: true, underline: const SizedBox(), dropdownColor: T.forest800, iconEnabledColor: T.textOnFocusPrimary,
                      value: s.branchId,
                      items: [for (final b in s.branches) DropdownMenuItem(value: b.$1, child: Row(children: [const Icon(Icons.location_on_outlined, size: 18, color: T.terra300), const SizedBox(width: T.s200), Text(ar ? b.$2 : b.$3, style: AppText.labelM(ar, T.textOnFocusPrimary))]))],
                      onChanged: (v) => v == null ? null : cubit.pickBranch(v),
                    ),
                  ),
                )
              else if (s.branches.length == 1)
                Padding(padding: const EdgeInsets.fromLTRB(T.s500, 0, T.s500, T.s200), child: Row(children: [const Icon(Icons.location_on_outlined, size: 18, color: T.terra300), const SizedBox(width: T.s200), Text(ar ? s.branches.first.$2 : s.branches.first.$3, style: AppText.labelM(ar, T.textOnFocusPrimary))])),
              Padding(
                padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s100),
                child: Row(children: [Text(Fmt.monthYear(today, ar), style: AppText.labelM(ar, T.textOnFocusPrimary)), const Spacer(), Text(context.t('بتوقيت القاهرة', 'Cairo time'), style: AppText.helper(ar, T.textOnFocusSecondary))]),
              ),
              Padding(padding: const EdgeInsets.fromLTRB(T.s500, 0, T.s500, T.s400), child: DayStrip(days: days, available: avail, selected: s.date, onPick: cubit.pickDate, onDark: true)),
            ]),
          ),
          Expanded(
            child: ListView(padding: screenPad, children: [
              if (s.loading) const Padding(padding: EdgeInsets.only(top: T.s400), child: SkeletonList(count: 2)),
              if (s.error != null) ErrorView(error: s.error, onRetry: cubit.load),
              if (!s.loading && s.error == null && s.slots.isEmpty)
                EmptyState(icon: Icons.event_busy_outlined, title: context.t('لا مواعيد خلال 14 يومًا', 'No times in the next 14 days'), body: context.t('جرّب فرعًا آخر أو ابحث بالتخصص.', 'Try another branch or search by specialty.')),
              if (s.demo) const Padding(padding: EdgeInsets.only(top: T.s300), child: DemoBadge()),
              if (!s.loading && s.slots.isNotEmpty) TimeGroups(slots: s.daySlots, selected: s.selected, onPick: cubit.pick),
              if (test != null && test!.needsPrep) ...[const SizedBox(height: T.s400), Text('${context.t('تنبيه', 'Note')}: ${context.t('تحليل واحد لكل حجز. لا يلزم اختيار طبيب.', 'One test per booking. No doctor needed.')} ${context.t('التحضير', 'Preparation')}: ${test!.prep(ar).first}', style: AppText.helper(ar))],
            ]),
          ),
        ]),
      );
    });
  }

  void _continue(BuildContext context, Slot slot) {
    final repo = context.read<DiscoveryRepository>();
    final draft = BookingDraft(
      slot: slot, doctor: doctor,
      serviceAr: doctor != null ? (service?.nameAr ?? 'كشف') : (test?.nameAr ?? ''),
      serviceEn: doctor != null ? (service?.nameEn ?? 'Consultation') : (test?.nameEn ?? ''),
      price: doctor != null ? (int.tryParse(doctor!.fee ?? '') ?? service?.price ?? 0) : (test?.price ?? 0),
      minutes: service?.minutes ?? test?.minutes ?? (slot.minutes == 0 ? 15 : slot.minutes),
      prepAr: test?.prepAr ?? const [], prepEn: test?.prepEn ?? const [],
    );
    startBooking(context, draft, repo);
  }
}
