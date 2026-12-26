import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../widgets/cards.dart';
import 'doctor_profile_screen.dart';

/// P-15 Department detail (hospital). Demo-backed (tenant route, GAP-03).
class DepartmentDetailScreen extends StatelessWidget {
  const DepartmentDetailScreen({super.key, required this.department, required this.provider});
  final Department department;
  final Provider provider;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return PageFrame(
      child: Column(children: [
        AppTopBar(title: department.name(ar), subtitle: '${provider.name} · ${department.branchOnly ?? context.t('كل الفروع', 'All branches')}'),
        Expanded(child: ListView(padding: screenPad, children: [
          const DemoBadge(),
          Text(department.desc(ar), style: AppText.bodyM(ar)),
          const Divider(height: T.s800, color: T.borderSubtle),
          Text(context.t('اختر التخصص', 'Choose a specialty'), style: AppText.heading(ar)),
          const SizedBox(height: T.s200),
          ListGroup(children: [
            for (final s in department.specialties)
              NavRow(title: s.name(ar), subtitle: context.t('${s.doctors} أطباء', '${s.doctors} doctors'), icon: s.icon == 'pulse' ? Icons.monitor_heart_outlined : (s.icon == 'steth' ? Icons.medical_services_outlined : Icons.favorite_border), onTap: () => pushIn(context, SpecialtyDoctorsScreen(specialty: s, provider: provider))),
          ]),
        ])),
      ]),
    );
  }
}

/// P-16 Specialty: doctors.
class SpecialtyDoctorsScreen extends StatelessWidget {
  const SpecialtyDoctorsScreen({super.key, required this.specialty, this.provider});
  final Specialty specialty;
  final Provider? provider;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<DiscoveryRepository>();
    return BlocProvider(
      create: (_) => LoadCubit<List<Doctor>>(() => repo.searchDoctors(specialtyCode: specialty.code, providerId: provider?.id)),
      child: Builder(builder: (context) {
        final ar = context.isAr;
        return PageFrame(
          child: Column(children: [
            AppTopBar(title: specialty.name(ar), subtitle: provider?.name),
            Expanded(child: ListView(padding: screenPad, children: [
              LoadView<List<Doctor>>(
                load: context.watch<LoadCubit<List<Doctor>>>().state,
                onRetry: () => context.read<LoadCubit<List<Doctor>>>().load(),
                builder: (c, l) => l.isEmpty ? EmptyState(icon: Icons.person_search_outlined, title: c.t('لا أطباء في هذا التخصص', 'No doctors in this specialty')) : Column(children: [for (final d in l) DoctorCard(doctor: d, showProvider: provider == null, onTap: () => pushIn(c, DoctorProfileScreen(doctor: d)))]),
              ),
            ])),
          ]),
        );
      }),
    );
  }
}
