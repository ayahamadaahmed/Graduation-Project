import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/ai_report_models.dart';
import '../../data/ai_report_repository.dart';
import 'ai_report_detail_screen.dart';

/// Doctor: the AI drafts waiting for a human decision.
class AiReportsListScreen extends StatelessWidget {
  const AiReportsListScreen({super.key});

  @override
  Widget build(BuildContext context) {
    return BlocProvider(
      create: (c) => LoadCubit<List<AiReport>>(
        () => c.read<AiReportRepository>().list(status: 'draft'),
      ),
      child: Builder(builder: (context) {
        final load = context.watch<LoadCubit<List<AiReport>>>().state;
        return PageFrame(
          child: Column(children: [
            AppTopBar(
              title: context.t('مراجعة النوتات', 'Note review'),
              subtitle: context.t('مسودات أنشأها مساعد النوتات', 'Drafts written by the notes assistant'),
            ),
            Expanded(
              child: RefreshIndicator(
                onRefresh: () => context.read<LoadCubit<List<AiReport>>>().load(silent: true),
                child: load.isLoading
                    ? const SkeletonList()
                    : load.isError
                        ? ErrorView(
                            error: load.error,
                            onRetry: () => context.read<LoadCubit<List<AiReport>>>().load(),
                          )
                        : Builder(builder: (context) {
                            final reports = load.data ?? const <AiReport>[];
                    if (load.error?.code == 'ai-reports-not-enabled') {
                      return ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s800),
                        EmptyState(
                          icon: Icons.auto_awesome_outlined,
                          title: context.t('مراجعة النوتات غير مُفعّلة على السيرفر بعد',
                              'Note review is not enabled on the server yet'),
                          body: context.t(
                            'الشاشة جاهزة، وبانتظار ربط خدمة النوتات. مفيش مسودات وهمية.',
                            'The screen is ready and waiting for the notes service. No fake drafts.',
                          ),
                        ),
                      ]);
                    }
                    if (reports.isEmpty) {
                      return ListView(padding: screenPad, children: [
                        const SizedBox(height: T.s800),
                        EmptyState(
                          icon: Icons.done_all,
                          title: context.t('لا توجد مسودات للمراجعة', 'No drafts to review'),
                          body: context.t(
                            'كل المسودات اتراجعت. أي مسودة جديدة هتظهر هنا.',
                            'Every draft has been reviewed. New ones show up here.',
                          ),
                        ),
                      ]);
                    }
                    final drafts = reports.where((r) => r.isDraft).toList();
                    final decided = reports.where((r) => !r.isDraft).toList();
                    return ListView(padding: screenPad, children: [
                      if (load.demo) ...[
                        const SizedBox(height: T.s300),
                        const DemoBadge(),
                      ],
                      if (drafts.isNotEmpty) ...[
                        const SizedBox(height: T.s300),
                        SectionTitle(context.t('بانتظار قرارك', 'Waiting for you')),
                        const SizedBox(height: T.s200),
                        for (final r in drafts) _Row(report: r),
                      ],
                      if (decided.isNotEmpty) ...[
                        const SizedBox(height: T.s400),
                        SectionTitle(context.t('تمت المراجعة', 'Reviewed')),
                        const SizedBox(height: T.s200),
                        for (final r in decided) _Row(report: r),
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

class _Row extends StatelessWidget {
  const _Row({required this.report});
  final AiReport report;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: () => pushIn(context, AiReportDetailScreen(id: report.id, seed: report)),
        child: Row(children: [
          const IconTile(Icons.auto_awesome_outlined),
          const SizedBox(width: T.s300),
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(report.patientName,
                  style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
              Text('${report.encounterId} · ${_confidence(report.confidence, ar)}',
                  style: AppText.helper(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
            ]),
          ),
          const SizedBox(width: T.s200),
          StatusPill(
            report.status == AiReportStatus.draft
                ? context.t('مسودة', 'Draft')
                : report.status == AiReportStatus.approved
                    ? context.t('معتمدة', 'Approved')
                    : context.t('مرفوضة', 'Rejected'),
            tone: report.status == AiReportStatus.draft
                ? Tone.accent
                : report.status == AiReportStatus.approved
                    ? Tone.success
                    : Tone.error,
          ),
        ]),
      ),
    );
  }

  String _confidence(double? c, bool ar) {
    if (c == null) return ar ? 'ثقة غير متاحة' : 'confidence not reported';
    return ar ? 'ثقة ${(c * 100).round()}%' : '${(c * 100).round()}% confidence';
  }
}
