import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/focus_panel.dart';
import '../../../../core/widgets/kit.dart';
import '../../../shell/state/tab_cubit.dart';
import '../../../teleconsult/UI/screens/waiting_room_screen.dart';
import '../../../teleconsult/data/teleconsult_models.dart';
import '../../data/appointment_models.dart';
import '../../state/appointments_cubit.dart';

StatusPill statusPill(BuildContext c, ApptStatus s) {
  switch (s) {
    case ApptStatus.confirmed: return StatusPill(c.t('مؤكَّد', 'Confirmed'), tone: Tone.success, icon: Icons.check);
    case ApptStatus.pending: return StatusPill(c.t('قيد التأكيد', 'Awaiting confirmation'), tone: Tone.accent, icon: Icons.schedule);
    case ApptStatus.cancelled: return StatusPill(c.t('ملغي', 'Cancelled'), tone: Tone.neutral);
    case ApptStatus.completed: return StatusPill(c.t('مكتمل', 'Completed'), tone: Tone.neutral, icon: Icons.check);
  }
}

/// P-25 My appointments. R0 (no list API, demo off) shows the "coming soon"
/// panel; with demo data the R1 list shows.
class MyAppointmentsScreen extends StatefulWidget {
  const MyAppointmentsScreen({super.key});
  @override
  State<MyAppointmentsScreen> createState() => _State();
}

class _State extends State<MyAppointmentsScreen> {
  int _tab = 0;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<AppointmentsCubit, List<Appointment>>(builder: (context, all) {
      final c = context.read<AppointmentsCubit>();
      final list = [c.upcoming, c.past, c.cancelled][_tab];
      return PageFrame(
        child: ListView(padding: screenPad, children: [
          Padding(padding: const EdgeInsets.only(top: T.s400, bottom: T.s300), child: Text(context.t('مواعيدي', 'My appointments'), style: AppText.titlePage(ar))),
          if (!c.demo) ...[
            FocusPanel(padding: const EdgeInsets.all(T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              const Icon(Icons.calendar_today_outlined, color: T.terra300),
              const SizedBox(height: T.s300),
              Text(context.t('مواعيدك ستظهر هنا قريبًا', 'Your appointments will appear here soon'), style: AppText.titleSection(ar, T.textOnFocusPrimary)),
              const SizedBox(height: T.s200),
              Text(context.t('حاليًا يتم الحجز عبر مكتب الاستقبال لدى مقدم الخدمة، ويصلك تأكيد الموعد منهم مباشرة.', 'For now booking is done through the provider front desk, and they confirm your appointment directly.'), style: AppText.bodyS(ar, T.textOnFocusSecondary)),
            ])),
            const Divider(height: T.s800, color: T.borderSubtle),
            Text(context.t('لحجز موعد الآن', 'To book now'), style: AppText.heading(ar)),
            const SizedBox(height: T.s200),
            for (final s in [context.t('1. ابحث عن الطبيب أو التحليل.', '1. Find the doctor or test.'), context.t('2. اختر الوقت المناسب لك.', '2. Pick a time that suits you.'), context.t('3. تواصل مع الفرع لتأكيد الحجز.', '3. Contact the branch to confirm.')]) Padding(padding: const EdgeInsets.only(bottom: 6), child: Text(s, style: AppText.bodyM(ar))),
            const SizedBox(height: T.s300),
            AppButton(label: context.t('ابحث عن رعاية', 'Find care'), onPressed: () => context.read<TabCubit>().go(1)),
          ] else ...[
            const DemoBadge(),
            SegmentTabs(labels: [context.t('القادمة', 'Upcoming'), context.t('السابقة', 'Past'), context.t('الملغاة', 'Cancelled')], index: _tab, onChanged: (i) => setState(() => _tab = i)),
            const SizedBox(height: T.s400),
            if (list.isEmpty) EmptyState(icon: Icons.event_available_outlined, title: context.t('لا مواعيد هنا', 'No appointments here'), body: _tab == 0 ? context.t('ابحث عن طبيب أو تحليل واحجز موعدًا.', 'Find a doctor or test and book a time.') : null),
            for (final a in list) AppointmentCard(a: a, onTap: () => pushIn(context, AppointmentDetailScreen(ref: a.ref))),
          ],
        ]),
      );
    });
  }
}

class AppointmentCard extends StatelessWidget {
  const AppointmentCard({super.key, required this.a, this.onTap});
  final Appointment a;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Row(children: [
          Container(width: 56, padding: const EdgeInsets.symmetric(vertical: T.s200), decoration: BoxDecoration(color: T.lime150, borderRadius: BorderRadius.circular(T.rM)), child: Column(children: [Text(Fmt.weekday(a.date, ar), style: AppText.labelS(ar)), Text('${a.date.day}', style: AppText.titleSection(ar))])),
          const SizedBox(width: T.s300),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [Directionality(textDirection: TextDirection.ltr, child: Text(a.start, style: AppText.value())), const SizedBox(width: T.s200), statusPill(context, a.status)]),
            Text('${a.doctor(ar) ?? a.service(ar)}${a.doctor(ar) != null ? ' · ${a.service(ar)}' : ''}', style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
            Text('${a.providerName} · ${a.branch(ar)}', style: AppText.helper(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
          ])),
        ]),
      ),
    );
  }
}

/// P-26 Appointment detail.
class AppointmentDetailScreen extends StatelessWidget {
  const AppointmentDetailScreen({super.key, required this.ref});
  final String ref;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return BlocBuilder<AppointmentsCubit, List<Appointment>>(builder: (context, _) {
      final a = context.read<AppointmentsCubit>().byRef(ref);
      if (a == null) return const PageFrame(child: AppTopBar());
      final active = a.isUpcoming;
      return PageFrame(
        fullBleedTop: true,
        bottom: active
            ? Row(children: [
                TextButton(onPressed: () => showCancelSheet(context, a), child: Text(context.t('إلغاء', 'Cancel'), style: AppText.labelM(ar, T.forest700))),
                const SizedBox(width: T.s200),
                Expanded(child: AppButton(kind: AppButtonKind.secondary, label: context.t('تغيير الموعد', 'Reschedule'), onPressed: () => pushFull(context, RescheduleScreen(ref: a.ref)))),
              ])
            : null,
        child: ListView(padding: EdgeInsets.zero, children: [
          ForestHeader(child: Column(children: [
            AppTopBar(onDark: true, actions: [RoundIconButton(Icons.ios_share, onDark: true, label: context.t('مشاركة', 'Share'), onTap: () { Fmt.copy(a.summary(ar)); toast(context, context.t('تم نسخ التفاصيل', 'Details copied')); })]),
            Padding(padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [Directionality(textDirection: TextDirection.ltr, child: Text(a.ref, style: AppText.value(T.textOnFocusSecondary))), const Spacer(), statusPill(context, a.status)]),
              const SizedBox(height: T.s200),
              Text('${Fmt.weekday(a.date, ar, long: true)} ${a.date.day} ${Fmt.month(a.date, ar, long: true)}', style: AppText.displayM(ar, T.textOnFocusPrimary)),
              Text('${a.start} · ${Fmt.minutes(a.minutes, ar)} · ${context.t('بتوقيت القاهرة', 'Cairo time')}', style: AppText.bodyS(ar, T.textOnFocusSecondary)),
            ])),
          ])),
          Padding(padding: const EdgeInsets.all(T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            const DemoBadge(),
            ListGroup(children: [
              KvRow(context.t('مقدم الخدمة', 'Provider'), a.providerName),
              KvRow(context.t('الفرع', 'Branch'), a.branch(ar)),
              if (a.doctor(ar) != null) KvRow(context.t('الطبيب', 'Doctor'), a.doctor(ar)),
              KvRow(context.t('الخدمة', 'Service'), '${a.service(ar)} · ${Fmt.minutes(a.minutes, ar)}'),
              KvRow(context.t('السعر', 'Price'), '${Fmt.money(a.price, ar)} · ${context.t('الدفع لدى مقدم الخدمة', 'pay at the provider')}'),
            ]),
            if (a.online && a.isUpcoming && a.status == ApptStatus.confirmed) ...[
              AppButton(
                icon: Icons.video_call_outlined,
                label: context.t('ادخل غرفة الانتظار', 'Enter waiting room'),
                onPressed: () => pushIn(
                  context,
                  WaitingRoomScreen(
                    isDoctor: false,
                    visit: TeleconsultVisit(
                      appointmentId: a.ref,
                      counterpart: a.doctor(ar) ?? a.providerName,
                      date: a.date,
                      start: a.start,
                      branchAr: a.branchAr,
                      branchEn: a.branchEn,
                      reasonAr: a.serviceAr,
                      reasonEn: a.serviceEn,
                      confirmed: true,
                    ),
                  ),
                ),
              ),
              const SizedBox(height: T.s300),
            ],
            if (a.address(ar) != null) ...[
              const SizedBox(height: T.s300),
              Row(children: [
                if (a.phone != null) Expanded(child: AppButton(icon: Icons.phone_outlined, label: context.t('اتصال', 'Call'), onPressed: () => launchUrl(Uri.parse('tel:${a.phone!.replaceAll(' ', '')}')))),
                if (a.phone != null) const SizedBox(width: T.s200),
                Expanded(child: AppButton(kind: AppButtonKind.secondary, icon: Icons.copy, label: context.t('نسخ العنوان', 'Copy address'), onPressed: () { Fmt.copy(a.address(ar)!); toast(context, context.t('تم نسخ العنوان', 'Address copied')); })),
              ]),
            ],
            SectionTitle(context.t('سجل الموعد', 'Appointment history')),
            for (final h in a.history) NavRow(title: ar ? h.$1 : h.$2, subtitle: Fmt.dayMonth(h.$3, ar), icon: Icons.event_available_outlined, chevron: false),
          ])),
        ]),
      );
    });
  }
}

/// P-27 Cancel appointment (bottom sheet).
Future<void> showCancelSheet(BuildContext context, Appointment a) async {
  final cubit = context.read<AppointmentsCubit>();
  final reasons = [context.t('لم أعد أستطيع الحضور', "I can't attend anymore"), context.t('حجزت موعدًا آخر', 'I booked another time'), context.t('سبب آخر', 'Other reason')];
  var sel = 0;
  final done = await showAppSheet<bool>(context, title: context.t('إلغاء الموعد', 'Cancel appointment'), builder: (c) {
    final ar = c.isAr;
    return StatefulBuilder(builder: (c, set) => Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      ListGroup(children: [
        if (a.doctor(ar) != null) KvRow(c.t('الطبيب', 'Doctor'), a.doctor(ar)),
        KvRow(c.t('الخدمة', 'Service'), '${a.service(ar)} · ${Fmt.minutes(a.minutes, ar)}'),
        KvRow(c.t('الموعد', 'When'), '${Fmt.dayLong(a.date, ar)} · ${a.start}'),
      ]),
      const SizedBox(height: T.s400),
      Text(c.t('سبب الإلغاء', 'Reason'), style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      Wrap(spacing: T.s200, runSpacing: T.s200, children: [for (var i = 0; i < reasons.length; i++) Pill(reasons[i], selected: sel == i, onTap: () => set(() => sel = i))]),
      const SizedBox(height: T.s300),
      Text(c.t('سيُتاح هذا الموعد لمرضى آخرين. لا يمكن التراجع عن الإلغاء.', 'This time becomes available to other patients. Cancelling cannot be undone.'), style: AppText.bodyS(ar)),
      const SizedBox(height: T.s400),
      AppButton(kind: AppButtonKind.destructive, label: c.t('إلغاء الموعد', 'Cancel appointment'), onPressed: () => Navigator.pop(c, true)),
      const SizedBox(height: T.s200),
      AppButton(kind: AppButtonKind.secondary, label: c.t('الإبقاء على الموعد', 'Keep appointment'), onPressed: () => Navigator.pop(c, false)),
    ]));
  });
  if (done == true) cubit.cancel(a.ref, reasons[sel]);
}

/// P-28 Reschedule (demo until GAP-01).
class RescheduleScreen extends StatefulWidget {
  const RescheduleScreen({super.key, required this.ref});
  final String ref;
  @override
  State<RescheduleScreen> createState() => _RescheduleState();
}

class _RescheduleState extends State<RescheduleScreen> {
  DateTime? _day;
  String? _time;
  late final Appointment a = context.read<AppointmentsCubit>().byRef(widget.ref)!;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final today = DateTime.now();
    final d0 = DateTime(today.year, today.month, today.day);
    final days = [for (var i = 0; i < 10; i++) d0.add(Duration(days: i + 1))].where((d) => d.weekday != DateTime.friday).take(6).toList();
    const times = ['09:15', '11:00', '11:45', '13:30', '16:00'];
    final ok = _day != null && _time != null;
    return PageFrame(
      bottom: AppButton(label: context.t('تأكيد التغيير', 'Confirm change'), onPressed: ok ? () { context.read<AppointmentsCubit>().reschedule(a.ref, _day!, _time!); Navigator.pop(context); } : null),
      child: Column(children: [
        AppTopBar(title: context.t('تغيير الموعد', 'Reschedule'), subtitle: '${a.doctor(ar) ?? a.providerName} · ${a.branch(ar)}'),
        Expanded(child: ListView(padding: screenPad, children: [
          const DemoBadge(),
          AppCard(child: Row(children: [
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(context.t('الحالي', 'Current'), style: AppText.helper(ar)), Text('${Fmt.dayLong(a.date, ar)} · ${a.start}', style: AppText.bodyM(ar).copyWith(decoration: TextDecoration.lineThrough, color: T.textTertiary))])),
            Icon(Directionality.of(context) == TextDirection.rtl ? Icons.chevron_left : Icons.chevron_right, color: T.textTertiary),
            Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(context.t('الجديد', 'New'), style: AppText.helper(ar)), Text(ok ? '${Fmt.dayLong(_day!, ar)} · $_time' : '-', style: AppText.labelM(ar, T.forest800))])),
          ])),
          const SizedBox(height: T.s300),
          SizedBox(height: 72, child: ListView.separated(scrollDirection: Axis.horizontal, itemCount: days.length, separatorBuilder: (_, __) => const SizedBox(width: T.s200), itemBuilder: (c, i) {
            final d = days[i];
            final sel = _day == d;
            return InkWell(borderRadius: BorderRadius.circular(T.rM), onTap: () => setState(() { _day = d; _time = null; }), child: Container(width: 56, decoration: BoxDecoration(color: sel ? T.forest700 : T.surface, borderRadius: BorderRadius.circular(T.rM), border: Border.all(color: T.borderSubtle)), child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [Text(Fmt.weekday(d, ar), style: AppText.labelS(ar, sel ? Colors.white : T.textSecondary)), Text('${d.day}', style: AppText.heading(ar, sel ? Colors.white : T.textPrimary))])));
          })),
          if (_day != null) ...[
            const SizedBox(height: T.s400),
            Wrap(spacing: T.s200, runSpacing: T.s200, children: [for (final t in times) InkWell(borderRadius: BorderRadius.circular(T.rM), onTap: () => setState(() => _time = t), child: Container(width: 76, height: 44, alignment: Alignment.center, decoration: BoxDecoration(color: _time == t ? T.forest700 : T.surface, borderRadius: BorderRadius.circular(T.rM), border: Border.all(color: _time == t ? T.forest700 : T.borderInput)), child: Text(t, style: AppText.value(_time == t ? Colors.white : T.textPrimary))))]),
          ],
        ])),
      ]),
    );
  }
}
