import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';
import '../../data/discovery_repository.dart';
import '../widgets/cards.dart';
import 'branch_detail_screen.dart';
import 'department_screens.dart';
import 'doctor_profile_screen.dart';
import 'lab_tests_screen.dart';

/// P-11 clinic, P-12 hospital, P-13 laboratory. Real: public provider list,
/// branches and /search/doctors?provider_id. Demo (labelled): departments,
/// services and lab tests (tenant routes).
class ProviderProfileScreen extends StatelessWidget {
  const ProviderProfileScreen({super.key, required this.provider});
  final Provider provider;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<DiscoveryRepository>();
    return MultiBlocProvider(providers: [
      BlocProvider(create: (_) => LoadCubit<List<Branch>>(() => repo.branches(provider.id))),
      BlocProvider(create: (_) => LoadCubit<List<Doctor>>(() => repo.searchDoctors(providerId: provider.id))),
      BlocProvider(create: (_) => LoadCubit<List<Department>>(() => repo.departments(provider.id))),
      BlocProvider(create: (_) => LoadCubit<List<LabTest>>(() => repo.labTests(provider.id))),
    ], child: _View(provider: provider));
  }
}

class _View extends StatefulWidget {
  const _View({required this.provider});
  final Provider provider;
  @override
  State<_View> createState() => _ViewState();
}

class _ViewState extends State<_View> {
  int _tab = 0;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final p = widget.provider;
    final isLab = p.orgType == 'laboratory';
    final isHosp = p.orgType == 'hospital';
    final labels = isLab
        ? [context.t('التحاليل', 'Tests'), context.t('الفروع', 'Branches'), context.t('عن المعمل', 'About')]
        : [context.t('نظرة عامة', 'Overview'), if (isHosp) context.t('الأقسام', 'Departments') else context.t('الخدمات', 'Services'), context.t('الأطباء', 'Doctors'), context.t('الفروع', 'Branches')];
    final branches = context.watch<LoadCubit<List<Branch>>>().state;
    final nb = branches.data?.length ?? 0;
    final govs = (branches.data ?? const <Branch>[]).map((b) => b.governorate).whereType<String>().toSet().length;
    final summary = isLab
        ? context.t('$nb فروع · لا يلزم طبيب للحجز · تحليل واحد لكل حجز', '$nb branches · no doctor needed · one test per booking')
        : context.t('$nb فروع · $govs محافظات', '$nb branches · $govs governorates');
    return PageFrame(
      fullBleedTop: true,
      child: ListView(padding: EdgeInsets.zero, children: [
        ForestHeader(
          child: Column(children: [
            AppTopBar(onDark: true, actions: [RoundIconButton(Icons.ios_share, onDark: true, label: context.t('مشاركة', 'Share'), onTap: () { Fmt.copy(p.name); toast(context, context.t('تم النسخ', 'Copied')); })]),
            Padding(
              padding: const EdgeInsets.fromLTRB(T.s500, T.s100, T.s500, T.s500),
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(child: Text(p.name, style: AppText.titlePage(ar, T.textOnFocusPrimary))),
                  Container(width: 56, height: 56, decoration: BoxDecoration(color: Colors.white.withValues(alpha: .1), borderRadius: BorderRadius.circular(T.rL)), child: Icon(orgIcon(p.orgType), color: T.terra300)),
                ]),
                const SizedBox(height: T.s200),
                Row(children: [StatusPill(orgLabel(context, p.orgType)), const SizedBox(width: T.s200), Icon(Icons.verified_user_outlined, size: 15, color: T.textOnFocusSecondary), const SizedBox(width: 4), Text(context.t('مقدم خدمة موثّق', 'Verified provider'), style: AppText.helper(ar, T.textOnFocusSecondary))]),
                const SizedBox(height: T.s200),
                Text(summary, style: AppText.bodyS(ar, T.textOnFocusSecondary)),
              ]),
            ),
          ]),
        ),
        Padding(padding: const EdgeInsets.fromLTRB(T.s500, T.s300, T.s500, 0), child: UnderlineTabs(labels: labels, index: _tab, onChanged: (i) => setState(() => _tab = i))),
        Padding(padding: const EdgeInsets.all(T.s500), child: _body(context, ar, isLab, isHosp)),
      ]),
    );
  }

  Widget _branches(BuildContext context) => LoadView<List<Branch>>(
        load: context.watch<LoadCubit<List<Branch>>>().state,
        onRetry: () => context.read<LoadCubit<List<Branch>>>().load(),
        builder: (c, list) => ListGroup(children: [for (final b in list) NavRow(title: b.name(c.isAr), subtitle: b.address(c.isAr) ?? b.governorate, icon: Icons.location_on_outlined, onTap: () => pushIn(c, BranchDetailScreen(branch: b, provider: widget.provider)))]),
      );

  Widget _doctors(BuildContext context) {
    final ar = context.isAr;
    return LoadView<List<Doctor>>(
      load: context.watch<LoadCubit<List<Doctor>>>().state,
      onRetry: () => context.read<LoadCubit<List<Doctor>>>().load(),
      builder: (c, list) => list.isEmpty ? Text(c.t('لا أطباء لعرضهم.', 'No doctors to show.'), style: AppText.bodyS(ar)) : Column(children: [for (final d in list) DoctorCard(doctor: d, showProvider: false, onTap: () => pushIn(c, DoctorProfileScreen(doctor: d)))]),
    );
  }

  Widget _body(BuildContext context, bool ar, bool isLab, bool isHosp) {
    final p = widget.provider;
    if (isLab) {
      switch (_tab) {
        case 0:
          final t = context.watch<LoadCubit<List<LabTest>>>().state;
          return LoadView<List<LabTest>>(load: t, onRetry: () => context.read<LoadCubit<List<LabTest>>>().load(), builder: (c, l) => TestList(tests: l, provider: p));
        case 1:
          return _branches(context);
        default:
          return Text(context.t('يظهر وصف المعمل وساعات العمل عند توفرها من مقدم الخدمة.', 'Lab description and hours appear when the provider publishes them.'), style: AppText.bodyS(ar));
      }
    }
    switch (_tab) {
      case 0:
        return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
          Text(context.t('الفروع', 'Branches'), style: AppText.heading(ar)),
          const SizedBox(height: T.s200),
          _branches(context),
        ]);
      case 1:
        if (isHosp) {
          return LoadView<List<Department>>(
            load: context.watch<LoadCubit<List<Department>>>().state,
            onRetry: () => context.read<LoadCubit<List<Department>>>().load(),
            builder: (c, l) => ListGroup(children: [for (final d in l) NavRow(title: d.name(ar), subtitle: c.t('${d.specialties.length} تخصصات', '${d.specialties.length} specialties'), icon: Icons.grid_view_rounded, onTap: () => pushIn(c, DepartmentDetailScreen(department: d, provider: p)))]),
          );
        }
        return ListGroup(children: [for (final s in DiscoveryDemoServices.list) KvRow(s.name(ar), '${Fmt.money(s.price, ar)} · ${s.minutes} min', mono: true)]);
      case 2:
        return _doctors(context);
      default:
        return _branches(context);
    }
  }
}

class DiscoveryDemoServices {
  static const list = [ServiceItem('كشف', 'Consultation', 450, 15), ServiceItem('متابعة', 'Follow-up', 250, 15)];
}
