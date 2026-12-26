import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'encounter_screen.dart';
import 'notes_screen.dart';
import 'order_screen.dart';
import 'reports_screen.dart';
import 'visits_screen.dart';

class ChartData {
  const ChartData({
    required this.history,
    required this.appointments,
  });
  final MedicalHistory history;
  final List<StaffAppointment> appointments;

  StaffAppointment? get next {
    final now = DateTime.now();
    for (final a in appointments) {
      final d = Fmt.date(a.date);
      if (d == null) continue;
      if (d.isAfter(DateTime(now.year, now.month, now.day - 1))) return a;
    }
    return appointments.isEmpty ? null : appointments.first;
  }
}

/// D-04. Chart overview: what the doctor needs before the visit, with the
/// three record lists one tap away.
class ChartScreen extends StatefulWidget {
  const ChartScreen({super.key, required this.patient});
  final PatientRef patient;
  @override
  State<ChartScreen> createState() => _State();
}

class _State extends State<ChartScreen> {
  late final LoadCubit<ChartData> _cubit = LoadCubit<ChartData>(() async {
    final repo = context.read<DoctorRepository>();
    final history = await repo.medicalHistory(widget.patient.id);
    List<StaffAppointment> appts = const [];
    try {
      appts = await repo.patientAppointments(widget.patient.id);
    } catch (_) {
      appts = const [];
    }
    return Result(ChartData(history: history, appointments: appts));
  });

  @override
  void dispose() {
    _cubit.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final p = widget.patient;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: p.name.isEmpty ? context.t('ملف المريض', 'Patient chart') : p.name),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<ChartData>, Load<ChartData>>(
              builder: (context, load) => LoadView<ChartData>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, data) => ListView(
                  padding: screenPad,
                  children: [
                    const SizedBox(height: T.s300),
                    PatientCard(patient: p),
                    const SizedBox(height: T.s400),
                    Row(children: [
                      Expanded(
                        child: AppButton(
                          label: context.t('زيارة', 'Encounter'),
                          onPressed: () => pushIn(
                              context,
                              EncounterScreen(
                                patientId: p.id,
                                patientName: p.name,
                                appointmentId: data.next?.id,
                              )),
                        ),
                      ),
                      const SizedBox(width: T.s300),
                      Expanded(
                        child: AppButton(
                          label: context.t('طلب', 'Order'),
                          kind: AppButtonKind.secondary,
                          onPressed: () => pushIn(context, OrderScreen(patient: p)),
                        ),
                      ),
                    ]),
                    const SizedBox(height: T.s600),
                    if (data.next != null) ...[
                      SectionTitle(context.t('أقرب موعد', 'Next appointment')),
                      const SizedBox(height: T.s300),
                      AppCard(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Row(children: [
                            Directionality(
                                textDirection: TextDirection.ltr,
                                child: Text(data.next!.reference,
                                    style: AppText.value())),
                            const Spacer(),
                            doctorStatusPill(context, data.next!.status),
                          ]),
                          const SizedBox(height: T.s200),
                          Text(
                            '${Fmt.dayMonth(Fmt.date(data.next!.date) ?? DateTime.now(), ar)} · ${Fmt.hm(data.next!.start)}',
                            style: AppText.bodyM(ar),
                          ),
                          if (data.next!.serviceName != null)
                            Text(data.next!.serviceName!, style: AppText.helper(ar)),
                        ]),
                      ),
                      const SizedBox(height: T.s600),
                    ],
                    SectionTitle(context.t('التشخيصات', 'Conditions'),
                        action: context.t('الكل', 'All')),
                    const SizedBox(height: T.s300),
                    if (data.history.conditions.isEmpty)
                      _emptyRow(context, context.t('لا تشخيصات مسجّلة', 'No conditions on file'))
                    else
                      for (final c in data.history.conditions)
                        _LineCard(
                          title: c.name,
                          meta: [c.icd10, c.status, c.severity]
                              .whereType<String>()
                              .where((e) => e.isNotEmpty)
                              .join(' · '),
                        ),
                    const SizedBox(height: T.s500),
                    SectionTitle(context.t('الحساسية', 'Allergies')),
                    const SizedBox(height: T.s300),
                    if (data.history.allergies.isEmpty)
                      _emptyRow(context, context.t('لا حساسية مسجّلة', 'No allergies on file'))
                    else
                      for (final a in data.history.allergies)
                        _LineCard(
                          title: a.allergen,
                          meta: [a.type, a.severity, a.reaction]
                              .whereType<String>()
                              .where((e) => e.isNotEmpty)
                              .join(' · '),
                          tone: a.severity.toLowerCase() == 'severe' ? Tone.error : null,
                        ),
                    const SizedBox(height: T.s500),
                    SectionTitle(context.t('الأدوية', 'Medications')),
                    const SizedBox(height: T.s300),
                    if (data.history.medications.isEmpty)
                      _emptyRow(context, context.t('لا أدوية حالية', 'No current medication'))
                    else
                      for (final m in data.history.medications)
                        _LineCard(
                          title: m.name,
                          meta: [m.dosage, m.frequency, m.route, m.status]
                              .whereType<String>()
                              .where((e) => e.isNotEmpty)
                              .join(' · '),
                        ),
                    const SizedBox(height: T.s600),
                    SectionTitle(context.t('السجلات', 'Records')),
                    const SizedBox(height: T.s300),
                    ListGroup(children: [
                      NavRow(
                        title: context.t('الزيارات', 'Visits'),
                        subtitle: context.t('كل الزيارات والملاحظات المرتبطة بها', 'Every visit'),
                        icon: Icons.history,
                        onTap: () => pushIn(context, VisitsScreen(patient: p)),
                      ),
                      NavRow(
                        title: context.t('التقارير', 'Reports'),
                        subtitle: context.t('تحاليل وأشعة', 'Labs and radiology'),
                        icon: Icons.description_outlined,
                        onTap: () => pushIn(context, ReportsScreen(patient: p)),
                      ),
                      NavRow(
                        title: context.t('الملاحظات السريرية', 'Clinical notes'),
                        subtitle: context.t('كتابة وتوقيع', 'Write and sign'),
                        icon: Icons.edit_note,
                        onTap: () => pushIn(context, NotesScreen(patient: p)),
                      ),
                    ]),
                    const SizedBox(height: T.s600),
                  ],
                ),
              ),
            ),
          ),
        ),
      ]),
    );
  }

  static Widget _emptyRow(BuildContext context, String text) => Padding(
        padding: const EdgeInsets.only(bottom: T.s200),
        child: Text(text, style: AppText.helper(context.isAr)),
      );
}

class _LineCard extends StatelessWidget {
  const _LineCard({required this.title, this.meta, this.tone});
  final String title;
  final String? meta;
  final Tone? tone;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s200),
      child: AppCard(
        padding: const EdgeInsets.all(T.s300),
        child: Row(children: [
          if (tone != null) ...[
            Icon(Icons.warning_amber_rounded, size: 18, color: T.error),
            const SizedBox(width: T.s200),
          ],
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: AppText.bodyM(ar)),
              if (meta != null && meta!.isNotEmpty)
                Text(meta!, style: AppText.helper(ar), maxLines: 2, overflow: TextOverflow.ellipsis),
            ]),
          ),
        ]),
      ),
    );
  }
}
