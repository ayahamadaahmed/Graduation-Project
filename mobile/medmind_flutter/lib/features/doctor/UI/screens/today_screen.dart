import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../../staff_auth/state/staff_auth_bloc.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import '../../../ai_reports/UI/screens/ai_reports_list_screen.dart';
import '../../../teleconsult/UI/screens/teleconsult_hub_screen.dart';
import 'break_glass_screen.dart';
import 'patient_lookup_screen.dart';
import 'staff_appointment_screen.dart';

/// D-01. The doctor's day. There is no staff worklist route in the backend
/// (GAP-07), so the list is demo data behind the flag; everything else on the
/// screen is real.
class TodayScreen extends StatelessWidget {
  const TodayScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final repo = context.read<DoctorRepository>();
    final staff = context.watch<StaffAuthBloc>().state;
    final day = repo.today();
    final name = context.t('دكتور', 'Doctor');
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Row(children: [
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(context.t('اليوم', 'Today'), style: AppText.titlePage(ar)),
                const SizedBox(height: 2),
                Text(
                  staff.doctorId == null
                      ? name
                      : context.t('طبيب · {id}', 'Doctor · {id}')
                          .replaceAll('{id}', staff.doctorId!),
                  style: AppText.helper(ar),
                  maxLines: 1,
                  overflow: TextOverflow.ellipsis,
                ),
              ]),
            ),
            RoundIconButton(Icons.lock_outline,
                label: context.t('وصول طارئ', 'Emergency access'),
                onTap: () => pushIn(context, const BreakGlassScreen())),
          ]),
        ),
        Row(children: [
          Expanded(
            child: AppButton(
              label: context.t('بحث عن مريض', 'Find patient'),
              kind: AppButtonKind.secondary,
              onPressed: () => pushIn(context, const PatientLookupScreen()),
            ),
          ),
          const SizedBox(width: T.s300),
          Expanded(
            child: AppButton(
              label: context.t('فتح موعد', 'Open appointment'),
              kind: AppButtonKind.secondary,
              onPressed: () => pushIn(context, const StaffAppointmentScreen()),
            ),
          ),
        ]),
        const SizedBox(height: T.s300),
        Row(children: [
          Expanded(
            child: AppButton(
              icon: Icons.auto_awesome_outlined,
              label: context.t('مراجعة النوتات', 'Note review'),
              kind: AppButtonKind.secondary,
              onPressed: () => pushIn(context, const AiReportsListScreen()),
            ),
          ),
          const SizedBox(width: T.s300),
          Expanded(
            child: AppButton(
              icon: Icons.video_call_outlined,
              label: context.t('زيارة مرئية', 'Video visits'),
              kind: AppButtonKind.secondary,
              onPressed: () => pushIn(context, const TeleconsultHubScreen(isDoctor: true)),
            ),
          ),
        ]),
        const SizedBox(height: T.s600),
        SectionTitle(context.t('مواعيد اليوم', "Today's appointments")),
        const SizedBox(height: T.s300),
        if (day.demo)
          DemoNote(text: context.t(
              'قائمة اليوم بيانات تجريبية: لا توجد واجهة لقائمة مواعيد الطاقم بعد.',
              'The day list is demo data: the backend has no staff worklist route yet.')),
        if (day.data.isEmpty)
          EmptyState(
              icon: Icons.event_available_outlined,
              title: context.t('لا مواعيد اليوم', 'Nothing booked today'),
              body: context.t('افتح موعدًا برقمه أو ابحث عن مريض.',
                  'Open an appointment by its reference, or find a patient.'))
        else
          for (final item in day.data) _TodayTile(item: item),
      ]),
    );
  }
}

class _TodayTile extends StatelessWidget {
  const _TodayTile({required this.item});
  final TodayItem item;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: item.reference == null
            ? null
            : () => pushIn(context,
                StaffAppointmentScreen(reference: item.reference)),
        child: Row(children: [
          Container(
            width: 62,
            padding: const EdgeInsets.symmetric(vertical: T.s200),
            decoration: BoxDecoration(
                color: T.lime150, borderRadius: BorderRadius.circular(T.rM)),
            child: Center(
              child: Directionality(
                textDirection: TextDirection.ltr,
                child: Text(item.time, style: AppText.value()),
              ),
            ),
          ),
          const SizedBox(width: T.s300),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(item.patientName,
                  style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
              const SizedBox(height: 2),
              Text(item.service, style: AppText.bodyS(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
            ]),
          ),
          doctorStatusPill(context, item.status),
        ]),
      ),
    );
  }
}
