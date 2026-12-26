import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/app_button.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../widgets/cards.dart';
import 'slot_picker_screen.dart';

/// P-18 Lab tests. Labs are real (/public/providers?org_type=laboratory);
/// the test catalogue is demo-backed (tenant route GAP-03 / GAP-06).
class LabTestsScreen extends StatelessWidget {
  const LabTestsScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final repo = context.read<DiscoveryRepository>();
    return BlocProvider(create: (_) => LoadCubit<List<Provider>>(() => repo.publicProviders(orgType: 'laboratory')), child: const _View());
  }
}

class _View extends StatefulWidget {
  const _View();
  @override
  State<_View> createState() => _ViewState();
}

class _ViewState extends State<_View> {
  Provider? _lab;
  String _q = '';
  LoadCubit<List<LabTest>>? _tests;

  @override
  void dispose() {
    _tests?.close();
    super.dispose();
  }

  void _select(Provider p) {
    _lab = p;
    _tests?.close();
    final repo = context.read<DiscoveryRepository>();
    _tests = LoadCubit<List<LabTest>>(() => repo.labTests(p.id));
    setState(() {});
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final labs = context.watch<LoadCubit<List<Provider>>>().state;
    if (_lab == null && labs.isReady && (labs.data?.isNotEmpty ?? false)) {
      WidgetsBinding.instance.addPostFrameCallback((_) => mounted && _lab == null ? _select(labs.data!.first) : null);
    }
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('التحاليل', 'Lab tests')),
        Expanded(child: ListView(padding: screenPad, children: [
          if (labs.isLoading) const SkeletonList(count: 1),
          if (labs.isError) ErrorView(error: labs.error, onRetry: () => context.read<LoadCubit<List<Provider>>>().load()),
          if (labs.isReady) ...[
            Text(context.t('المعمل', 'Laboratory'), style: AppText.labelM(ar)),
            const SizedBox(height: T.s200),
            DropdownButtonFormField<String>(
              initialValue: _lab?.id,
              decoration: InputDecoration(border: OutlineInputBorder(borderRadius: BorderRadius.circular(T.rL)), filled: true, fillColor: T.surface),
              items: [for (final p in labs.data!) DropdownMenuItem(value: p.id, child: Text(p.name))],
              onChanged: (v) => _select(labs.data!.firstWhere((e) => e.id == v)),
            ),
            const SizedBox(height: T.s200),
            Text(context.t('البحث في كل المعامل يتوفر لاحقًا.', 'Searching across all labs is coming later.'), style: AppText.helper(ar)),
            const SizedBox(height: T.s300),
            SearchField(hint: context.t('ابحث عن تحليل', 'Search a test'), onSubmitted: (v) => setState(() => _q = v.trim().toLowerCase())),
            const SizedBox(height: T.s300),
            if (_tests != null)
              BlocBuilder<LoadCubit<List<LabTest>>, Load<List<LabTest>>>(
                bloc: _tests,
                builder: (c, s) => LoadView<List<LabTest>>(load: s, onRetry: () => _tests!.load(), builder: (c, l) => TestList(tests: l.where((t) => _q.isEmpty || '${t.nameAr} ${t.nameEn}'.toLowerCase().contains(_q)).toList(), provider: _lab!)),
              ),
          ],
        ])),
      ]),
    );
  }
}

class TestList extends StatelessWidget {
  const TestList({super.key, required this.tests, required this.provider});
  final List<LabTest> tests;
  final Provider provider;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return ListGroup(children: [
      for (final t in tests)
        NavRow(
          title: t.name(ar), icon: Icons.science_outlined,
          subtitle: '${Fmt.money(t.price, ar)} · ${t.needsPrep ? context.t('يحتاج تحضيرًا', 'Preparation needed') : context.t('بدون تحضير', 'No preparation')}',
          leadingIconBg: t.needsPrep ? T.terra50 : T.lime150, iconFg: t.needsPrep ? T.terra600 : T.forest700,
          onTap: () => pushIn(context, TestDetailScreen(test: t, provider: provider)),
        ),
    ]);
  }
}

/// P-19 Lab test detail.
class TestDetailScreen extends StatelessWidget {
  const TestDetailScreen({super.key, required this.test, required this.provider});
  final LabTest test;
  final Provider provider;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    Widget stat(String v, String l) => Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(v, style: AppText.value(T.textOnFocusPrimary).copyWith(fontSize: 17)), Text(l, style: AppText.helper(ar, T.textOnFocusSecondary))]));
    return PageFrame(
      fullBleedTop: true,
      bottom: Row(children: [
        Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [Text(context.t('الدفع لدى المعمل', 'Pay at the lab'), style: AppText.helper(ar)), Text(Fmt.money(test.price, ar), style: AppText.value())])),
        SizedBox(width: 190, child: AppButton(label: context.t('اختر الفرع والموعد', 'Choose branch and time'), onPressed: () => pushFull(context, SlotPickerScreen(lab: provider, test: test)))),
      ]),
      child: ListView(padding: EdgeInsets.zero, children: [
        ForestHeader(child: Column(children: [
          AppTopBar(onDark: true, actions: [RoundIconButton(Icons.ios_share, onDark: true, label: context.t('مشاركة', 'Share'), onTap: () { Fmt.copy('${test.name(ar)} · ${provider.name}'); toast(context, context.t('تم النسخ', 'Copied')); })]),
          Padding(padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s800 + T.s200), child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(provider.name, style: AppText.bodyS(ar, T.textOnFocusSecondary)),
            Text(test.name(ar), style: AppText.displayM(ar, T.textOnFocusPrimary)),
            const SizedBox(height: T.s300),
            Row(children: [stat(Fmt.money(test.price, ar), context.t('السعر', 'Price')), stat(Fmt.minutes(test.minutes, ar), context.t('مدة الزيارة', 'Visit time')), stat(context.t('لا يلزم', 'Not needed'), context.t('طبيب', 'Doctor'))]),
          ])),
        ])),
        Padding(padding: const EdgeInsets.symmetric(horizontal: T.s500), child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          const SizedBox(height: T.s400),
          const DemoBadge(),
          if (test.needsPrep)
            AppCard(color: T.surface, child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Row(children: [Expanded(child: Text(context.t('التحضير مطلوب', 'Preparation required'), style: AppText.titleSection(ar))), const Icon(Icons.info_outline, color: T.info)]),
              const SizedBox(height: T.s200),
              for (var i = 0; i < test.prep(ar).length; i++) Padding(padding: const EdgeInsets.only(bottom: 4), child: Text('${i + 1}. ${test.prep(ar)[i]}', style: AppText.bodyM(ar))),
              Text(context.t('التعليمات كما نشرها المعمل.', 'Instructions as published by the lab.'), style: AppText.helper(ar)),
            ])),
          const Divider(height: T.s800, color: T.borderSubtle),
          Text(context.t('أين يتوفر؟', 'Where is it available?'), style: AppText.heading(ar)),
          const SizedBox(height: T.s200),
          Text(context.t('متاح في كل فروع ${provider.name}. اختر الفرع في الخطوة التالية.', 'Available at every ${provider.name} branch. Pick the branch in the next step.'), style: AppText.bodyM(ar)),
          const SizedBox(height: T.s800),
        ])),
      ]),
    );
  }
}
