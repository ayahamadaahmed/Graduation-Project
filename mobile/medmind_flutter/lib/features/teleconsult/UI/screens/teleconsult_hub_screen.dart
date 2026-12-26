import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/teleconsult_models.dart';
import '../../data/teleconsult_repository.dart';
import 'waiting_room_screen.dart';

/// Online visits: the ones coming up and the ones already done.
class TeleconsultHubScreen extends StatelessWidget {
  const TeleconsultHubScreen({super.key, this.isDoctor = false});

  final bool isDoctor;

  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (c) => LoadCubit<List<TeleconsultVisit>>(
        () => c.read<TeleconsultRepository>().visits(),
      ),
      child: Builder(builder: (context) {
        final load = context.watch<LoadCubit<List<TeleconsultVisit>>>().state;
        return PageFrame(
          child: Column(children: [
            AppTopBar(
              title: context.t('الزيارات المرئية', 'Video visits'),
              subtitle: isDoctor
                  ? context.t('عيادتك عن بُعد', 'Your remote clinic')
                  : context.t('استشاراتك عن بُعد', 'Your online consultations'),
            ),
            Expanded(
              child: RefreshIndicator(
                onRefresh: () =>
                    context.read<LoadCubit<List<TeleconsultVisit>>>().load(silent: true),
                child: load.isLoading
                    ? const SkeletonList()
                    : load.isError
                        ? ErrorView(
                            error: load.error,
                            onRetry: () => context.read<LoadCubit<List<TeleconsultVisit>>>().load(),
                          )
                        : Builder(builder: (context) {
                            final visits = load.data ?? const <TeleconsultVisit>[];
                    final upcoming = visits.where((v) => !v.past).toList();
                    final past = visits.where((v) => v.past).toList();
                    if (visits.isEmpty) {
                      return ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s800),
                        EmptyState(
                          icon: Icons.videocam_off_outlined,
                          title: context.t('لا زيارات مرئية', 'No video visits'),
                          body: context.t(
                            'تُفتح الزيارة المرئية من موعد مؤكَّد من نوع استشارة عن بُعد.',
                            'A video visit opens from a confirmed online consultation.',
                          ),
                        ),
                      ]);
                    }
                    return ListView(padding: screenPad, children: [
                      if (load.demo) ...[
                        const SizedBox(height: T.s300),
                        const DemoBadge(),
                      ],
                      if (upcoming.isNotEmpty) ...[
                        const SizedBox(height: T.s300),
                        SectionTitle(context.t('القادمة', 'Upcoming')),
                        const SizedBox(height: T.s200),
                        for (final v in upcoming) _VisitTile(visit: v, isDoctor: isDoctor),
                      ],
                      if (past.isNotEmpty) ...[
                        const SizedBox(height: T.s400),
                        SectionTitle(context.t('السابقة', 'Past')),
                        const SizedBox(height: T.s200),
                        for (final v in past) _VisitTile(visit: v, isDoctor: isDoctor),
                      ],
                      const SizedBox(height: T.s800),
                    ]);
                  },
                ),
              ),
            ),
          ]),
        );
      }),
    );
  }
}

class _VisitTile extends StatelessWidget {
  const _VisitTile({required this.visit, required this.isDoctor});

  final TeleconsultVisit visit;
  final bool isDoctor;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final canJoin = !visit.past && visit.confirmed && !visit.ended;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Row(children: [
            Container(
              width: 56,
              padding: const EdgeInsets.symmetric(vertical: T.s200),
              decoration: BoxDecoration(
                color: T.lime150,
                borderRadius: BorderRadius.circular(T.rM),
              ),
              child: Column(children: [
                Text(Fmt.weekday(visit.date, ar), style: AppText.labelS(ar)),
                Text('${visit.date.day}', style: AppText.titleSection(ar)),
              ]),
            ),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Directionality(
                    textDirection: TextDirection.ltr,
                    child: Text(visit.start, style: AppText.value()),
                  ),
                  const SizedBox(width: T.s200),
                  StatusPill(
                    visit.past
                        ? context.t('انتهت', 'Ended')
                        : visit.confirmed
                            ? context.t('مؤكَّد', 'Confirmed')
                            : context.t('قيد التأكيد', 'Awaiting confirmation'),
                    tone: visit.past
                        ? Tone.neutral
                        : visit.confirmed
                            ? Tone.success
                            : Tone.accent,
                  ),
                ]),
                Text(visit.counterpart,
                    style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
                Text(visit.branch(ar),
                    style: AppText.helper(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
              ]),
            ),
          ]),
          if (visit.reason(ar).isNotEmpty) ...[
            const SizedBox(height: T.s200),
            Text(visit.reason(ar), style: AppText.bodyS(ar)),
          ],
          if (canJoin) ...[
            const SizedBox(height: T.s300),
            AppButton(
              icon: Icons.video_call_outlined,
              label: context.t('ادخل غرفة الانتظار', 'Enter waiting room'),
              onPressed: () => pushIn(
                context,
                WaitingRoomScreen(visit: visit, isDoctor: isDoctor),
              ),
            ),
          ],
        ]),
      ),
    );
  }
}
