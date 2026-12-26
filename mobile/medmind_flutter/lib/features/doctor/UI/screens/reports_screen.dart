import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../../../core/widgets/status_banner.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';

/// D-06. Reports for this patient. Lab reports open the typed result list;
/// radiology detail has its own route and is opened the same way once the
/// backend returns one.
class ReportsScreen extends StatefulWidget {
  const ReportsScreen({super.key, required this.patient});
  final PatientRef patient;
  @override
  State<ReportsScreen> createState() => _State();
}

class _State extends State<ReportsScreen> {
  int _tab = 0;
  static const _types = ['', 'lab', 'radiology'];
  late LoadCubit<List<ReportSummary>> _cubit = _make('');

  LoadCubit<List<ReportSummary>> _make(String type) =>
      LoadCubit<List<ReportSummary>>(() async => Result(
          await context
              .read<DoctorRepository>()
              .reports(widget.patient.id, type: type)));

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
        AppTopBar(title: context.t('التقارير', 'Reports')),
        Padding(
          padding: const EdgeInsets.symmetric(horizontal: T.s500),
          child: SegmentTabs(
            labels: [
              context.t('الكل', 'All'),
              context.t('تحاليل', 'Lab'),
              context.t('أشعة', 'Radiology'),
            ],
            index: _tab,
            onChanged: (i) {
              setState(() {
                _tab = i;
                _cubit.close();
                _cubit = _make(_types[i]);
              });
            },
          ),
        ),
        const SizedBox(height: T.s300),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<List<ReportSummary>>, Load<List<ReportSummary>>>(
              builder: (context, load) => LoadView<List<ReportSummary>>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, reports) => reports.isEmpty
                    ? EmptyState(
                        icon: Icons.description_outlined,
                        title: context.t('لا تقارير', 'No reports'),
                        body: context.t('تُصدر التقارير من المعمل أو الأشعة.',
                            'Reports are released by the lab or radiology.'))
                    : ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s300),
                        for (final r in reports)
                          Padding(
                            padding: const EdgeInsets.only(bottom: T.s300),
                            child: AppCard(
                              onTap: r.type == 'lab'
                                  ? () => pushIn(
                                      context,
                                      LabReportScreen(
                                          patient: widget.patient, reportId: r.id))
                                  : null,
                              child: Row(children: [
                                IconTile(
                                  r.type == 'lab'
                                      ? Icons.science_outlined
                                      : Icons.monitor_heart_outlined,
                                  size: 40,
                                ),
                                const SizedBox(width: T.s300),
                                Expanded(
                                  child: Column(
                                      crossAxisAlignment: CrossAxisAlignment.start,
                                      children: [
                                        Text(
                                            r.type == 'lab'
                                                ? context.t('تقرير تحاليل', 'Lab report')
                                                : context.t('تقرير أشعة', 'Radiology report'),
                                            style: AppText.heading(ar)),
                                        Text(
                                          [
                                            r.category,
                                            Fmt.dateTime(r.createdAt) == null
                                                ? r.createdAt
                                                : Fmt.dayMonth(
                                                    Fmt.dateTime(r.createdAt)!, ar),
                                          ].whereType<String>().where((e) => e.isNotEmpty).join(' · '),
                                          style: AppText.helper(ar),
                                        ),
                                      ]),
                                ),
                                doctorStatusPill(context, r.status),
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

/// Lab report detail: one row per analyte with its flag.
class LabReportScreen extends StatefulWidget {
  const LabReportScreen({super.key, required this.patient, required this.reportId});
  final PatientRef patient;
  final String reportId;
  @override
  State<LabReportScreen> createState() => _LabState();
}

class _LabState extends State<LabReportScreen> {
  late final LoadCubit<LabReportDetail> _cubit = LoadCubit<LabReportDetail>(
      () async => Result(await context
          .read<DoctorRepository>()
          .labReport(widget.patient.id, widget.reportId)));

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
        AppTopBar(title: context.t('تقرير تحاليل', 'Lab report')),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<LabReportDetail>, Load<LabReportDetail>>(
              builder: (context, load) => LoadView<LabReportDetail>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, r) => ListView(padding: screenPad, children: [
                  const SizedBox(height: T.s300),
                  Row(children: [
                    Expanded(
                        child: Text(widget.patient.name,
                            style: AppText.titleSection(ar))),
                    doctorStatusPill(context, r.status),
                  ]),
                  const SizedBox(height: T.s200),
                  if (r.unreadable.isNotEmpty)
                    StatusBanner(
                      kind: BannerKind.warning,
                      title: context.t('حقول غير مقروءة في الأصل', 'Some fields were unreadable'),
                      body: r.unreadable.join(' · '),
                    ),
                  const SizedBox(height: T.s400),
                  if (r.results.isEmpty)
                    EmptyState(
                        icon: Icons.science_outlined,
                        title: context.t('لا نتائج بعد', 'No results yet'))
                  else
                    for (final item in r.results)
                      Padding(
                        padding: const EdgeInsets.only(bottom: T.s200),
                        child: AppCard(
                          padding: const EdgeInsets.all(T.s300),
                          child: Row(children: [
                            Expanded(
                              child: Column(
                                  crossAxisAlignment: CrossAxisAlignment.start,
                                  children: [
                                    Text(item.name, style: AppText.bodyM(ar)),
                                    if (item.referenceText != null)
                                      Text(item.referenceText!,
                                          style: AppText.helper(ar)),
                                  ]),
                            ),
                            Column(crossAxisAlignment: CrossAxisAlignment.end, children: [
                              Directionality(
                                textDirection: TextDirection.ltr,
                                child: Text(
                                    '${item.value?.toString() ?? '—'} ${item.unit ?? ''}',
                                    style: AppText.value()),
                              ),
                              if (item.flag.isNotEmpty && item.flag != 'normal')
                                Text(item.flag,
                                    style: AppText.labelS(ar, T.error)),
                            ]),
                          ]),
                        ),
                      ),
                  const SizedBox(height: T.s600),
                ]),
              ),
            ),
          ),
        ),
      ]),
    );
  }
}
