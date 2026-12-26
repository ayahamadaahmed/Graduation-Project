import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../widgets/slot_widgets.dart';
import 'slot_picker_screen.dart';

/// P-17 Doctor profile. Real: /search/doctors row + /search/availability.
/// Demo (labelled): services list (tenant route), bio, photo, branches (GAP-04).
class DoctorProfileScreen extends StatelessWidget {
  const DoctorProfileScreen({super.key, required this.doctor});
  final Doctor doctor;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<DiscoveryRepository>();
    return MultiBlocProvider(
      providers: [
        BlocProvider(create: (_) => LoadCubit<List<Slot>>(() {
              final n = DateTime.now();
              return repo.availability(from: n, to: n.add(const Duration(days: 14)), doctorId: doctor.id);
            })),
        BlocProvider(create: (_) => LoadCubit<List<ServiceItem>>(() => repo.doctorServices(doctor.id))),
      ],
      child: _View(doctor: doctor),
    );
  }
}

class _View extends StatefulWidget {
  const _View({required this.doctor});
  final Doctor doctor;
  @override
  State<_View> createState() => _ViewState();
}

class _ViewState extends State<_View> {
  DateTime? _day;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final d = widget.doctor;
    final slotsLoad = context.watch<LoadCubit<List<Slot>>>().state;
    final svcLoad = context.watch<LoadCubit<List<ServiceItem>>>().state;
    final slots = slotsLoad.data ?? const <Slot>[];
    final byDay = <String, List<Slot>>{};
    for (final s in slots) {
      byDay.putIfAbsent(Fmt.iso(s.date), () => []).add(s);
    }
    final keys = byDay.keys.toList()..sort();
    final selDay = _day ?? (keys.isEmpty ? null : Fmt.date(keys.first));
    final today = DateTime.now();
    final d0 = DateTime(today.year, today.month, today.day);
    final days = [for (var i = 0; i < 7; i++) d0.add(Duration(days: i))];
    final fee = d.fee == null ? null : Fmt.money(d.fee, ar);
    final svc = (svcLoad.data == null || svcLoad.data!.isEmpty) ? null : svcLoad.data!.first;
    Widget stat(String v, String l) => Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Directionality(textDirection: TextDirection.ltr, child: Text(v, style: AppText.value(T.textOnFocusPrimary).copyWith(fontSize: 18))), Text(l, style: AppText.helper(ar, T.textOnFocusSecondary))]));
    return PageFrame(
      fullBleedTop: true,
      bottom: Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
          Text(context.t('السعر للعلم فقط. الدفع لدى مقدم الخدمة', 'Price is informational. Pay at the provider'), style: AppText.helper(ar)),
          if (fee != null) Directionality(textDirection: TextDirection.ltr, child: Text('$fee · ${svc?.minutes ?? 15} min', style: AppText.value())),
        ])),
        const SizedBox(width: T.s300),
        SizedBox(width: 150, child: AppButton(label: context.t('اختر موعدًا', 'Choose a time'), onPressed: () => pushFull(context, SlotPickerScreen(doctor: d, service: svc)))),
      ]),
      child: ListView(padding: EdgeInsets.zero, children: [
        ForestHeader(
          child: Column(children: [
            AppTopBar(onDark: true, actions: [RoundIconButton(Icons.ios_share, onDark: true, label: context.t('مشاركة', 'Share'), onTap: () {
              Fmt.copy('${d.name(ar)} · ${d.specialty(ar)} · ${d.providerName}');
              toast(context, context.t('تم النسخ', 'Copied'));
            })]),
            Padding(
              padding: const EdgeInsets.fromLTRB(T.s500, T.s200, T.s500, T.s300),
              child: Row(children: [
                Avatar(d.initials(ar), size: 72),
                const SizedBox(width: T.s400),
                Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(d.name(ar), style: AppText.titlePage(ar, T.textOnFocusPrimary)),
                  Text('${d.specialty(ar)} · ${d.providerName}', style: AppText.bodyS(ar, T.textOnFocusSecondary)),
                ])),
              ]),
            ),
            Padding(
              padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s800 + T.s400),
              child: Row(children: [
                stat(fee ?? '-', context.t('الكشف', 'Consultation')),
                stat(d.years == null ? '-' : '${d.years} ${context.t('سنة', 'yrs')}', context.t('الخبرة', 'Experience')),
                stat(d.accepting ? context.t('نعم', 'Yes') : context.t('لا', 'No'), context.t('مرضى جدد', 'New patients')),
              ]),
            ),
          ]),
        ),
        Transform.translate(
          offset: const Offset(0, -T.s800),
          child: Padding(
            padding: const EdgeInsets.symmetric(horizontal: T.s500),
            child: AppCard(
              padding: const EdgeInsets.all(T.s400),
              child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Row(children: [Text(context.t('أقرب المواعيد', 'Next available'), style: AppText.titleSection(ar)), const Spacer(), Text(context.t('بتوقيت القاهرة', 'Cairo time'), style: AppText.helper(ar))]),
                const SizedBox(height: T.s300),
                if (slotsLoad.isLoading) const Skeleton(height: 72, radius: T.rM),
                if (slotsLoad.isError) ErrorView(error: slotsLoad.error, onRetry: () => context.read<LoadCubit<List<Slot>>>().load()),
                if (slotsLoad.isReady && slots.isEmpty) Text(context.t('لا مواعيد متاحة خلال 14 يومًا.', 'No times in the next 14 days.'), style: AppText.bodyS(ar)),
                if (slotsLoad.isReady && slots.isNotEmpty) ...[
                  DayStrip(days: days, available: keys.toSet(), selected: selDay, onPick: (v) => setState(() => _day = v)),
                  TimeGroups(slots: byDay[selDay == null ? '' : Fmt.iso(selDay)] ?? const [], selected: null, single: true, onPick: (s) => pushFull(context, SlotPickerScreen(doctor: d, service: svc))),
                ],
              ]),
            ),
          ),
        ),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: T.s500),
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            if (slotsLoad.demo || svcLoad.demo) const DemoBadge(),
            Text(context.t('الخدمات', 'Services'), style: AppText.heading(ar)),
            const SizedBox(height: T.s200),
            if (svcLoad.data != null)
              ListGroup(children: [for (final s in svcLoad.data!) KvRow(s.name(ar), '${Fmt.money(s.price, ar)} · ${s.minutes} min', mono: true)]),
            const SectionTitle2(),
            Text(context.t('تظهر النبذة والصورة والفروع عند توفر بيانات الطبيب العامة.', 'Bio, photo and branches appear when the public doctor profile is available.'), style: AppText.bodyS(ar)),
            const SizedBox(height: T.s800),
          ]),
        ),
      ]),
    );
  }
}

class SectionTitle2 extends StatelessWidget {
  const SectionTitle2({super.key});
  @override
  Widget build(BuildContext context) => SectionTitle(context.t('نبذة', 'About'));
}
