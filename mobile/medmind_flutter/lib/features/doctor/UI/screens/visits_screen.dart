import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';
import 'notes_screen.dart';

/// D-05. Every encounter for this patient, newest first.
class VisitsScreen extends StatefulWidget {
  const VisitsScreen({super.key, required this.patient});
  final PatientRef patient;
  @override
  State<VisitsScreen> createState() => _State();
}

class _State extends State<VisitsScreen> {
  late final LoadCubit<List<VisitItem>> _cubit = LoadCubit<List<VisitItem>>(
      () async => Result(
          await context.read<DoctorRepository>().visits(widget.patient.id)));

  @override
  void dispose() {
    _cubit.close();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('الزيارات', 'Visits')),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<List<VisitItem>>, Load<List<VisitItem>>>(
              builder: (context, load) => LoadView<List<VisitItem>>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, visits) => visits.isEmpty
                    ? EmptyState(
                        icon: Icons.history,
                        title: context.t('لا زيارات', 'No visits yet'),
                        body: context.t('تظهر الزيارات بعد أول Encounter.',
                            'Visits appear after the first encounter.'))
                    : ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s300),
                        for (final v in visits)
                          Padding(
                            padding: const EdgeInsets.only(bottom: T.s300),
                            child: AppCard(
                              onTap: () => pushIn(
                                  context,
                                  NotesScreen(
                                      patient: widget.patient,
                                      encounterId: v.encounterId)),
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Row(children: [
                                      Expanded(
                                          child: Text(
                                              Fmt.dateTime(v.startedAt) == null
                                                  ? v.startedAt
                                                  : Fmt.dayMonth(
                                                      Fmt.dateTime(v.startedAt)!,
                                                      ar),
                                              style: AppText.heading(ar))),
                                      doctorStatusPill(context, v.status),
                                    ]),
                                    const SizedBox(height: 4),
                                    Text(
                                      [
                                        v.type,
                                        v.doctor(ar),
                                        v.branch(ar),
                                      ].whereType<String>().where((e) => e.isNotEmpty).join(' · '),
                                      style: AppText.bodyS(ar),
                                    ),
                                  ]),
                            ),
                          ),
                      ]),
              ),
            ),
          ),
        ),
      ]),
    );
  }
}
