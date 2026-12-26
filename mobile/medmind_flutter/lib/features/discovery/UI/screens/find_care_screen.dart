import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../../state/search_cubit.dart';
import '../widgets/cards.dart';
import 'department_screens.dart';
import 'lab_tests_screen.dart';
import 'search_results_screen.dart';

/// P-08 Find care.
class FindCareScreen extends StatelessWidget {
  const FindCareScreen({super.key});

  void _go(BuildContext c, {String q = '', int tab = 0, SearchFilters f = const SearchFilters()}) {
    c.read<SearchCubit>().start(query: q, tab: tab, filters: f);
    pushIn(c, const SearchResultsScreen());
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final tiles = [
      (Icons.medical_services_outlined, context.t('الأطباء', 'Doctors'), context.t('حسب التخصص', 'By specialty'), () => _go(context)),
      (Icons.home_work_outlined, context.t('العيادات', 'Clinics'), '', () => _go(context, tab: 1, f: const SearchFilters(orgType: 'clinic'))),
      (Icons.local_hospital_outlined, context.t('المستشفيات', 'Hospitals'), context.t('حسب القسم', 'By department'), () => _go(context, tab: 1, f: const SearchFilters(orgType: 'hospital'))),
      (Icons.science_outlined, context.t('المعامل', 'Labs'), '', () => _go(context, tab: 1, f: const SearchFilters(orgType: 'laboratory'))),
      (Icons.description_outlined, context.t('التحاليل', 'Lab tests'), context.t('ابدأ بالتحليل', 'Start with the test'), () => pushIn(context, const LabTestsScreen())),
      (Icons.grid_view_rounded, context.t('التخصصات', 'Specialties'), '', () => pushIn(context, const SpecialtiesScreen())),
    ];
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(padding: const EdgeInsets.only(top: T.s400, bottom: T.s300), child: Text(context.t('ابحث عن رعاية', 'Find care'), style: AppText.titlePage(ar))),
        SearchField(hint: context.t('ابحث عن طبيب أو مستشفى أو تحليل', 'Search a doctor, hospital or test'), onSubmitted: (q) => _go(context, q: q)),
        const SizedBox(height: T.s300),
        Wrap(spacing: T.s200, children: [
          Pill(context.t('القاهرة', 'Cairo'), selected: true, icon: Icons.location_on_outlined, onTap: () => _go(context, f: const SearchFilters(governorate: 'Cairo'))),
          Pill(context.t('أقرب موعد متاح', 'Earliest available'), icon: Icons.schedule, onTap: () => _go(context, tab: 2)),
        ]),
        const SizedBox(height: T.s400),
        GridView.count(
          crossAxisCount: 3, shrinkWrap: true, physics: const NeverScrollableScrollPhysics(),
          mainAxisSpacing: T.s300, crossAxisSpacing: T.s300, childAspectRatio: .78,
          children: [
            for (final t in tiles)
              AppCard(
                onTap: t.$4, padding: const EdgeInsets.all(T.s300),
                child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                  Icon(t.$1, color: T.forest700),
                  const Spacer(),
                  Text(t.$2, style: AppText.heading(ar)),
                  if (t.$3.isNotEmpty) Text(t.$3, style: AppText.helper(ar)),
                ]),
              ),
          ],
        ),
        const Divider(height: T.s800, color: T.borderSubtle),
        Text(context.t('تخصصات شائعة', 'Popular specialties'), style: AppText.heading(ar)),
        const SizedBox(height: T.s300),
        Wrap(spacing: T.s200, runSpacing: T.s200, children: [
          for (final s in context.read<DiscoveryRepository>().popularSpecialties())
            Pill(s.name(ar), onTap: () => pushIn(context, SpecialtyDoctorsScreen(specialty: s))),
        ]),
        const SizedBox(height: T.s300),
        Text(context.t('القائمة جزئية حتى يتوفر بحث شامل بالتخصصات.', 'This list is partial until full specialty search is available.'), style: AppText.helper(ar)),
      ]),
    );
  }
}

/// All specialties we know (popular list for now).
class SpecialtiesScreen extends StatelessWidget {
  const SpecialtiesScreen({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final list = context.read<DiscoveryRepository>().popularSpecialties();
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: context.t('التخصصات', 'Specialties')),
        Expanded(child: ListView(padding: screenPad, children: [
          ListGroup(children: [for (final s in list) NavRow(title: s.name(ar), icon: Icons.grid_view_rounded, onTap: () => pushIn(context, SpecialtyDoctorsScreen(specialty: s)))]),
        ])),
      ]),
    );
  }
}
