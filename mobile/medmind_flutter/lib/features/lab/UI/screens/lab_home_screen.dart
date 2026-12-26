import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/lab_models.dart';
import '../widgets/lab_kit.dart';
import 'lab_bookings_screen.dart';
import 'lab_queue_screen.dart';
import 'lab_report_screen.dart';

/// L-01 · the laboratory's day: specimens in, results out. Every figure is
/// counted from the demo state for this laboratory, and appointment, specimen
/// and report status are always shown as three separate things.
class LabHomeScreen extends StatelessWidget {
  const LabHomeScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<LabSnapshot>, Load<LabSnapshot>>(
        builder: (context, load) {
          if (load.isLoading) {
            return ListView(padding: screenPad, children: const [SkeletonList(count: 4)]);
          }
          if (load.isError) {
            return ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<LabSnapshot>>().load());
          }
          final s = load.data!;
          final arrived = s.view('arrived');
          final collected = s
              .view('collected')
              .where((b) => s.activeResultFor(b.id) == null)
              .toList();
          final drafts = s.results.where((r) => r.status == LabReportStatus.draft).toList();
          final returned = drafts.where((r) => (r.returnedReason ?? '').isNotEmpty).toList();
          final underReview =
              s.results.where((r) => r.status == LabReportStatus.underReview).toList();
          final reviewed = s.results.where((r) => r.status == LabReportStatus.reviewed).toList();
          final reviewMine = underReview.where((r) => s.actionsFor(r).contains('approve')).length;
          final queueRows = [...underReview, ...reviewed];
          final released = s.results
              .where((r) => r.status == LabReportStatus.released)
              .toList()
            ..sort((a, b) => b.date.compareTo(a.date));

          final next = <Widget>[
            if (arrived.isNotEmpty)
              _NextRow(
                count: arrived.length,
                label: arrived.length == 1
                    ? context.t('مريض حضر · اسحب العينة', 'patient checked in · collect the specimen')
                    : context.t('مرضى حضروا · اسحب العينات',
                        'patients checked in · collect the specimens'),
                onTap: () => pushIn(context,
                    const LabBookingsScreen(initialView: 'arrived', asPushed: true)),
              ),
            if (collected.isNotEmpty)
              _NextRow(
                count: collected.length,
                label: collected.length == 1
                    ? context.t('عينة مسحوبة · أدخل النتائج', 'specimen collected · enter the results')
                    : context.t('عينات مسحوبة · أدخل النتائج',
                        'specimens collected · enter the results'),
                onTap: () => pushIn(context,
                    const LabBookingsScreen(initialView: 'collected', asPushed: true)),
              ),
            if (returned.isNotEmpty)
              _NextRow(
                count: returned.length,
                label: returned.length == 1
                    ? context.t('نتيجة أعيدت للتصحيح', 'result returned for correction')
                    : context.t('نتائج أعيدت للتصحيح', 'results returned for correction'),
                onTap: () => pushIn(context, const LabQueueScreen(asPushed: true)),
              ),
            if (drafts.isNotEmpty)
              _NextRow(
                count: drafts.length,
                label: drafts.length == 1
                    ? context.t('مسودة نتيجة لإكمالها', 'result draft to finish')
                    : context.t('مسودات نتائج لإكمالها', 'result drafts to finish'),
                onTap: () => pushIn(context, const LabQueueScreen(asPushed: true)),
              ),
            if (s.isReviewer && reviewMine > 0)
              _NextRow(
                count: reviewMine,
                label: reviewMine == 1
                    ? context.t('نتيجة بانتظار مراجعتك', 'result waiting for your review')
                    : context.t('نتائج بانتظار مراجعتك', 'results waiting for your review'),
                onTap: () => pushIn(context,
                    const LabQueueScreen(initialStatus: LabReportStatus.underReview, asPushed: true)),
              )
            else if (underReview.isNotEmpty)
              _NextRow(
                count: underReview.length,
                label: underReview.length == 1
                    ? context.t('نتيجة بانتظار مراجع تشخيصي',
                        'result waiting for a diagnostic reviewer')
                    : context.t('نتائج بانتظار مراجع تشخيصي',
                        'results waiting for a diagnostic reviewer'),
                onTap: () => pushIn(context,
                    const LabQueueScreen(initialStatus: LabReportStatus.underReview, asPushed: true)),
              ),
            if (reviewed.isNotEmpty)
              _NextRow(
                count: reviewed.length,
                label: reviewed.length == 1
                    ? context.t('نتيجة تمت مراجعتها يمكنك إصدارها',
                        'reviewed result you can release')
                    : context.t('نتائج تمت مراجعتها يمكنك إصدارها',
                        'reviewed results you can release'),
                onTap: () => pushIn(context,
                    const LabQueueScreen(initialStatus: LabReportStatus.reviewed, asPushed: true)),
              ),
          ];

          return ListView(padding: screenPad, children: [
            Padding(
              padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
              child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Expanded(
                  child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                    Text(context.t('المختبر', 'Lab'), style: AppText.titlePage(ar)),
                    const SizedBox(height: 2),
                    Text('${Fmt.dayLong(s.today, ar)} · فرع المعادي',
                        style: AppText.helper(ar)),
                  ]),
                ),
              ]),
            ),
            if (load.demo) const DemoBadge(),
            Text(
              s.isReviewer
                  ? context.t(
                      'فريق المعمل · مراجع تشخيصي: يمكنك مراجعة وإصدار النتائج التي لم تُدخلها أو ترسلها.',
                      'Lab staff · diagnostic reviewer: you can review and release results you did not enter or submit.')
                  : context.t(
                      'فريق المعمل: سحب العينات وإدخال النتائج وإرسالها للمراجعة. يصدرها مراجع تشخيصي.',
                      'Lab staff: collect specimens, enter results and submit them for review. A diagnostic reviewer releases them.'),
              style: AppText.bodyS(ar),
            ),
            const SizedBox(height: T.s400),
            Text(context.t('العينات', 'Specimens'), style: AppText.labelM(ar)),
            const SizedBox(height: T.s200),
            SizedBox(
              height: 96,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                StatTile(
                  label: context.t('متوقع اليوم', 'Expected today'),
                  count: s.expectedToday,
                  onTap: () => pushIn(context, const LabBookingsScreen(asPushed: true)),
                ),
                const SizedBox(width: T.s200),
                StatTile(
                  label: context.t('بانتظار سحب العينة', 'Awaiting collection'),
                  count: s.awaitingCollection,
                  due: s.awaitingCollection > 0,
                  onTap: () => pushIn(context,
                      const LabBookingsScreen(initialView: 'arrived', asPushed: true)),
                ),
                const SizedBox(width: T.s200),
                StatTile(
                  label: context.t('تحاليل قيد التنفيذ', 'Tests in progress'),
                  count: s.inProgress,
                  onTap: () => pushIn(context,
                      const LabBookingsScreen(initialView: 'collected', asPushed: true)),
                ),
              ]),
            ),
            const SizedBox(height: T.s400),
            Text(context.t('النتائج', 'Results'), style: AppText.labelM(ar)),
            const SizedBox(height: T.s200),
            SizedBox(
              height: 96,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                StatTile(
                  label: context.t('بانتظار المراجعة', 'Awaiting review'),
                  count: s.awaitingReview,
                  due: s.awaitingReview > 0,
                  onTap: () => pushIn(context,
                      const LabQueueScreen(initialStatus: LabReportStatus.underReview, asPushed: true)),
                ),
                const SizedBox(width: T.s200),
                StatTile(
                  label: context.t('تمت المراجعة · لم تصدر', 'Reviewed · not released'),
                  count: s.reviewedNotReleased,
                  onTap: () => pushIn(context,
                      const LabQueueScreen(initialStatus: LabReportStatus.reviewed, asPushed: true)),
                ),
                const SizedBox(width: T.s200),
                StatTile(
                  label: context.t('صادرة', 'Released'),
                  count: s.released,
                  onTap: () => pushIn(context,
                      const LabQueueScreen(initialStatus: LabReportStatus.released, asPushed: true)),
                ),
              ]),
            ),
            const SizedBox(height: T.s300),
            Text(
              context.t(
                  'مكتب الاستقبال: ${s.pendingRequests} طلب حجز بانتظار التأكيد · ${s.confirmedUpcoming} حجز مؤكد قادم. يؤكد مكتب استقبال المعمل الحجوزات وينقلها ويسجل الحضور، وليس فريق المعمل.',
                  'Front desk: ${s.pendingRequests} booking request(s) waiting for confirmation · ${s.confirmedUpcoming} confirmed upcoming. Bookings are confirmed, moved and checked in by the lab front desk, not by lab staff.'),
              style: AppText.helper(ar),
            ),
            const SizedBox(height: T.s400),
            Row(children: [
              Expanded(child: Text(context.t('الإجراءات التالية', 'Next actions'),
                  style: AppText.titleSection(ar))),
            ]),
            const SizedBox(height: T.s200),
            if (next.isEmpty)
              Text(context.t('لا شيء بانتظارك الآن.', 'Nothing is waiting for you right now.'),
                  style: AppText.bodyS(ar))
            else
              AppCard(padding: EdgeInsets.zero, child: Column(children: next)),
            const SizedBox(height: T.s500),
            SectionTitle(
              context.t('حضروا اليوم', 'Arrived today'),
              action: context.t('كل الحجوزات', 'All bookings'),
              onAction: () => pushIn(context, const LabBookingsScreen(asPushed: true)),
            ),
            if (arrived.isEmpty)
              Text(
                  context.t('لا يوجد مريض بانتظار سحب العينة.',
                      'No checked-in patient is waiting for collection.'),
                  style: AppText.bodyS(ar))
            else
              for (final b in arrived.take(5))
                Padding(
                  padding: const EdgeInsets.only(bottom: T.s300),
                  child: AppCard(
                    onTap: () => pushIn(context,
                        const LabBookingsScreen(initialView: 'arrived', asPushed: true)),
                    child: Row(children: [
                      const IconTile(Icons.science_outlined),
                      const SizedBox(width: T.s300),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text('${b.time} · ${b.patientName}',
                              style: AppText.heading(ar),
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis),
                          const SizedBox(height: 2),
                          Text('${b.testName} · ${b.branch}', style: AppText.helper(ar)),
                        ]),
                      ),
                      specimenPill(context, b.specimenStatus),
                    ]),
                  ),
                ),
            const SizedBox(height: T.s400),
            SectionTitle(
              context.t('قائمة المراجعة', 'Review queue'),
              action: context.t('قائمة التقارير', 'Report queue'),
              onAction: () => pushIn(context, const LabQueueScreen(asPushed: true)),
            ),
            if (queueRows.isEmpty)
              Text(
                  context.t('لا توجد نتيجة بانتظار المراجعة أو الإصدار.',
                      'No result is waiting for review or release.'),
                  style: AppText.bodyS(ar))
            else
              for (final r in queueRows.take(5))
                Padding(
                  padding: const EdgeInsets.only(bottom: T.s300),
                  child: AppCard(
                    onTap: () => pushIn(context, LabReportScreen(reportId: r.id)),
                    child: Row(children: [
                      const IconTile(Icons.description_outlined),
                      const SizedBox(width: T.s300),
                      Expanded(
                        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                          Text(r.testName, style: AppText.heading(ar), maxLines: 1),
                          const SizedBox(height: 2),
                          Text('${r.patientName} · ${r.id}', style: AppText.helper(ar)),
                        ]),
                      ),
                      reportPill(context, r.status),
                    ]),
                  ),
                ),
            if (released.isNotEmpty) ...[
              const SizedBox(height: T.s300),
              Text(context.t('أحدث نتيجة صادرة', 'Latest released'), style: AppText.labelM(ar)),
              const SizedBox(height: T.s200),
              AppCard(
                onTap: () => pushIn(context, LabReportScreen(reportId: released.first.id)),
                child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                  Row(children: [
                    Expanded(
                      child: Text('${released.first.testName} · ${released.first.patientName}',
                          style: AppText.bodyS(ar, T.textPrimary)),
                    ),
                    reportPill(context, released.first.status),
                  ]),
                  const SizedBox(height: T.s300),
                  ResultValues(rows: released.first.rows),
                ]),
              ),
            ],
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }
}

class _NextRow extends StatelessWidget {
  const _NextRow({required this.count, required this.label, required this.onTap});
  final int count;
  final String label;
  final VoidCallback onTap;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
        child: Row(children: [
          const Icon(Icons.playlist_add_check, size: 18, color: T.textTertiary),
          const SizedBox(width: T.s300),
          Expanded(
            child: Text.rich(TextSpan(children: [
              TextSpan(
                  text: '$count ',
                  style: AppText.value().copyWith(fontWeight: FontWeight.w700)),
              TextSpan(text: label, style: AppText.bodyS(ar, T.textPrimary)),
            ])),
          ),
          Icon(Directionality.of(context) == TextDirection.rtl
              ? Icons.chevron_left
              : Icons.chevron_right, size: 18, color: T.textTertiary),
        ]),
      ),
    );
  }
}
