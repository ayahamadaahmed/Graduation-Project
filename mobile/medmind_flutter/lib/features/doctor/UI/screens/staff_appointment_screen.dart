import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'chart_screen.dart';
import 'encounter_screen.dart';

/// D-02. An appointment by its reference, with the way into the patient's
/// chart and into the encounter for this visit.
class StaffAppointmentScreen extends StatefulWidget {
  const StaffAppointmentScreen({super.key, this.reference});
  final String? reference;
  @override
  State<StaffAppointmentScreen> createState() => _State();
}

class _State extends State<StaffAppointmentScreen> {
  late final _ref = TextEditingController(text: widget.reference ?? '');
  LoadCubit<StaffAppointment>? _cubit;

  @override
  void initState() {
    super.initState();
    if ((widget.reference ?? '').isNotEmpty) _load(widget.reference!);
  }

  void _load(String reference) {
    final repo = context.read<DoctorRepository>();
    final cubit = LoadCubit<StaffAppointment>(
        () async => Result(await repo.appointment(reference.trim())));
    setState(() => _cubit = cubit);
  }

  @override
  void dispose() {
    _ref.dispose();
    _cubit?.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final cubit = _cubit;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('فتح موعد', 'Open appointment')),
        Expanded(
          child: ListView(padding: screenPad, children: [
            const SizedBox(height: T.s300),
            AppTextField(
              controller: _ref,
              label: context.t('رقم الموعد', 'Appointment reference'),
              helper: context.t('مثال: MM-2401-8842', 'For example MM-2401-8842'),
              mono: true,
            ),
            const SizedBox(height: T.s300),
            AppButton(
              label: context.t('عرض الموعد', 'Show appointment'),
              onPressed: () {
                final ref = _ref.text.trim();
                if (ref.isNotEmpty) _load(ref);
              },
            ),
            const SizedBox(height: T.s600),
            if (cubit != null)
              BlocProvider.value(
                value: cubit,
                child: BlocBuilder<LoadCubit<StaffAppointment>, Load<StaffAppointment>>(
                  builder: (context, load) => LoadView<StaffAppointment>(
                    load: load,
                    onRetry: () => cubit.load(),
                    builder: (context, a) => _AppointmentBody(appointment: a),
                  ),
                ),
              ),
          ]),
        ),
      ]),
    );
  }
}

class _AppointmentBody extends StatelessWidget {
  const _AppointmentBody({required this.appointment});
  final StaffAppointment appointment;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final a = appointment;
    final when = Fmt.date(a.date);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Directionality(
                textDirection: TextDirection.ltr,
                child: Text(a.reference, style: AppText.value())),
            const Spacer(),
            doctorStatusPill(context, a.status),
          ]),
          const SizedBox(height: T.s300),
          Text(a.patientName, style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          KvRow(context.t('التاريخ', 'Date'),
              when == null ? a.date : Fmt.dayMonth(when, ar)),
          KvRow(context.t('الوقت', 'Time'), '${Fmt.hm(a.start)} – ${Fmt.hm(a.end)}'),
          if (a.serviceName != null) KvRow(context.t('الخدمة', 'Service'), a.serviceName),
          if (a.doctorName != null) KvRow(context.t('الطبيب', 'Doctor'), a.doctorName),
          if (a.branchName != null) KvRow(context.t('الفرع', 'Branch'), a.branchName),
          if (a.phone != null) KvRow(context.t('الهاتف', 'Phone'), a.phone, mono: true),
          if (a.channel != null) KvRow(context.t('القناة', 'Channel'), a.channel),
          if (a.notes != null) KvRow(context.t('ملاحظات', 'Notes'), a.notes),
        ]),
      ),
      const SizedBox(height: T.s400),
      AppButton(
        label: context.t('فتح ملف المريض', "Open patient chart"),
        kind: AppButtonKind.secondary,
        onPressed: () => pushIn(
            context,
            ChartScreen(
              patient: PatientRef(
                id: a.patientId,
                code: '',
                name: a.patientName,
                phone: a.phone,
              ),
            )),
      ),
      const SizedBox(height: T.s300),
      AppButton(
        label: context.t('بدء الزيارة (Encounter)', 'Start encounter'),
        onPressed: () => pushIn(
            context,
            EncounterScreen(
              patientId: a.patientId,
              patientName: a.patientName,
              appointmentId: a.id,
            )),
      ),
    ]);
  }
}
