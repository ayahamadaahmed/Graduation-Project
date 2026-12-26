import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/lab_models.dart';
import '../widgets/lab_kit.dart';
import 'lab_report_screen.dart';

/// L-08 · the laboratory's report queue: results of this lab, with the status
/// of each one. Nothing reaches the patient until a reviewer releases it.
class LabQueueScreen extends StatefulWidget {
  const LabQueueScreen({super.key, this.initialStatus, this.asPushed = false});
  final LabReportStatus? initialStatus;
  final bool asPushed;
  @override
  State<LabQueueScreen> createState() => _LabQueueScreenState();
}

class _LabQueueScreenState extends State<LabQueueScreen> {
  final _search = TextEditingController();
  late LabReportStatus? _status = widget.initialStatus;

  @override
  void dispose() {
    _search.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: BlocBuilder<LoadCubit<LabSnapshot>, Load<LabSnapshot>>(
        builder: (context, load) {
          if (load.isLoading) {
            return ListView(padding: screenPad, children: const [SkeletonList(count: 3)]);
          }
          if (load.isError) {
            return ErrorView(error: load.error, onRetry: () => context.read<LoadCubit<LabSnapshot>>().load());
          }
          final s = load.data!;
          final needle = _search.text.trim().toLowerCase();
          final rows = s.results.where((r) {
            if (_status != null && r.status != _status) return false;
            if (needle.isEmpty) return true;
            return [r.patientName, r.patientId, r.id, r.encounter, r.specimenBarcode]
                .any((x) => x.toLowerCase().contains(needle));
          }).toList()
            ..sort((a, b) {
              final byStatus = a.status.index.compareTo(b.status.index);
              return byStatus != 0 ? byStatus : b.date.compareTo(a.date);
            });

          return ListView(padding: screenPad, children: [
            if (widget.asPushed)
              AppTopBar(title: context.t('قائمة التقارير', 'Report queue'))
            else
              Padding(
                padding: const EdgeInsets.only(top: T.s400, bottom: T.s200),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Text(context.t('قائمة التقارير', 'Report queue'), style: AppText.titlePage(ar)),
                  const SizedBox(height: 2),
                  Text(
                      context.t(
                          'نتائج معملك. لا يصل شيء إلى المريض حتى يصدره مراجع.',
                          'Results of your laboratory. Nothing reaches the patient until a reviewer releases it.'),
                      style: AppText.helper(ar)),
                ]),
              ),
            if (load.demo) const DemoBadge(),
            AppTextField(
              controller: _search,
              label: context.t('المريض أو المرجع', 'Patient or reference'),
              helper: context.t('الاسم أو الرقم أو الزيارة أو الباركود',
                  'Name, ID, encounter or barcode'),
              onChanged: (_) => setState(() {}),
            ),
            const SizedBox(height: T.s300),
            SizedBox(
              height: 44,
              child: ListView(scrollDirection: Axis.horizontal, children: [
                Pill(context.t('كل الحالات', 'All statuses'),
                    selected: _status == null, onTap: () => setState(() => _status = null)),
                for (final st in LabReportStatus.values) ...[
                  const SizedBox(width: T.s200),
                  Pill(labReportStatusLabel(st, ar),
                      selected: _status == st,
                      onTap: () => setState(() => _status = _status == st ? null : st)),
                ],
              ]),
            ),
            const SizedBox(height: T.s400),
            if (rows.isEmpty)
              EmptyState(
                icon: Icons.fact_check_outlined,
                title: context.t('لا توجد تقارير تطابق الفلاتر.',
                    'No reports match your filters.'),
              )
            else
              for (final r in rows)
                LabReportCard(
                  result: r,
                  onTap: () => pushIn(context, LabReportScreen(reportId: r.id)),
                ),
            const SizedBox(height: T.s300),
            Text(
                context.t(
                    'تبدأ النتائج الجديدة من حجز المعمل بعد سحب العينة (حجوزات المعمل ← إدخال النتائج).',
                    'New results start from a lab booking once the specimen is collected (Lab bookings → Enter results).'),
                style: AppText.helper(ar)),
            const SizedBox(height: T.s600),
          ]);
        },
      ),
    );
  }
}
