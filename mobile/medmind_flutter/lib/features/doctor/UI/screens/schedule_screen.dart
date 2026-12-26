import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../../staff_auth/state/staff_auth_bloc.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'time_off_screen.dart';

/// D-13. Free slots come from the doctor availability route; the booked list
/// has no doctor-scoped endpoint yet (GAP-09) so it stays demo data.
class ScheduleScreen extends StatefulWidget {
  const ScheduleScreen({super.key});
  @override
  State<ScheduleScreen> createState() => _State();
}

class _State extends State<ScheduleScreen> {
  LoadCubit<List<SlotItem>>? _cubit;

  @override
  void initState() {
    super.initState();
    WidgetsBinding.instance.addPostFrameCallback((_) => _start());
  }

  void _start() {
    if (!mounted) return;
    final doctorId = context.read<StaffAuthBloc>().state.doctorId;
    if (doctorId == null) return;
    final repo = context.read<DoctorRepository>();
    setState(() {
      _cubit = LoadCubit<List<SlotItem>>(
          () async => Result(await repo.availability(doctorId, DateTime.now())));
    });
  }

  @override
  void dispose() {
    _cubit?.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final doctorId = context.watch<StaffAuthBloc>().state.doctorId;
    final repo = context.read<DoctorRepository>();
    final booked = repo.bookedSlots();
    final cubit = _cubit;
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Row(children: [
            Expanded(
                child: Text(context.t('جدولي', 'My schedule'),
                    style: AppText.titlePage(ar))),
            TextButton(
              onPressed: () => pushIn(context, const TimeOffScreen()),
              child: Text(context.t('إجازة', 'Time off'),
                  style: AppText.labelM(ar, T.forest700)),
            ),
          ]),
        ),
        if (doctorId == null)
          StatusBanner(
            kind: BannerKind.info,
            title: context.t('لا يوجد معرّف طبيب في الجلسة',
                'No doctor id in this session'),
            body: context.t(
                'حسابك ليس مرتبطًا بملف طبيب، لذلك لا يمكن قراءة المواعيد المتاحة.',
                'Your account is not linked to a doctor record, so free slots cannot be read.'),
          )
        else if (cubit == null)
          const SkeletonList(count: 3)
        else
          BlocProvider.value(
            value: cubit,
            child: BlocBuilder<LoadCubit<List<SlotItem>>, Load<List<SlotItem>>>(
              builder: (context, load) => LoadView<List<SlotItem>>(
                load: load,
                onRetry: () => cubit.load(),
                builder: (context, slots) => Column(
                    crossAxisAlignment: CrossAxisAlignment.stretch,
                    children: [
                      SectionTitle(context.t('المواعيد المتاحة', 'Free slots')),
                      const SizedBox(height: T.s200),
                      if (slots.isEmpty)
                        Text(context.t('لا مواعيد متاحة هذا الأسبوع.',
                                'No free slots this week.'),
                            style: AppText.helper(ar))
                      else
                        for (final s in slots.take(20))
                          Padding(
                            padding: const EdgeInsets.only(bottom: T.s200),
                            child: AppCard(
                              padding: const EdgeInsets.all(T.s300),
                              child: Row(children: [
                                Expanded(
                                  child: Text(
                                    '${Fmt.dayMonth(Fmt.date(s.date) ?? DateTime.now(), ar)} · ${Fmt.hm(s.start)} – ${Fmt.hm(s.end)}',
                                    style: AppText.bodyM(ar),
                                  ),
                                ),
                                Text(s.branch(ar) ?? '', style: AppText.helper(ar)),
                              ]),
                            ),
                          ),
                    ]),
              ),
            ),
          ),
        const SizedBox(height: T.s600),
        SectionTitle(context.t('المحجوز', 'Booked')),
        const SizedBox(height: T.s200),
        if (booked.demo)
          DemoNote(text: context.t(
              'قائمة المحجوز تجريبية: لا توجد واجهة لقائمة مواعيد الطبيب بعد.',
              'The booked list is demo data: there is no doctor-scoped appointment list yet.')),
        for (final line in booked.data)
          Padding(
            padding: const EdgeInsets.only(bottom: T.s200),
            child: AppCard(
              padding: const EdgeInsets.all(T.s300),
              child: Row(children: [
                const Icon(Icons.event_available, size: 18, color: T.forest700),
                const SizedBox(width: T.s300),
                Expanded(child: Text(line, style: AppText.bodyM(ar))),
              ]),
            ),
          ),
        const SizedBox(height: T.s600),
      ]),
    );
  }
}
