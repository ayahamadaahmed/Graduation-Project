import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:url_launcher/url_launcher.dart';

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
import 'doctor_profile_screen.dart';

/// P-14 Branch detail. The public API only gives name, address and
/// governorate (GAP-05): call / WhatsApp / directions buttons and hours
/// show only when the branch has them (demo branches do).
class BranchDetailScreen extends StatelessWidget {
  const BranchDetailScreen({super.key, required this.branch, required this.provider});
  final Branch branch;
  final Provider provider;

  @override
  Widget build(BuildContext context) {
    final repo = context.read<DiscoveryRepository>();
    return BlocProvider(
      create: (_) => LoadCubit<List<Doctor>>(() => repo.searchDoctors(providerId: provider.id, branchId: branch.id)),
      child: Builder(builder: (context) {
        final ar = context.isAr;
        final b = branch;
        final addr = b.address(ar);
        return PageFrame(
          child: Column(children: [
            AppTopBar(title: b.name(ar), subtitle: provider.name),
            Expanded(child: ListView(padding: screenPad, children: [
              AppCard(child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
                Row(children: [
                  const Icon(Icons.location_on_outlined, color: T.forest700),
                  const SizedBox(width: T.s300),
                  Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [Text(addr ?? context.t('العنوان غير متوفر', 'Address not available'), style: AppText.bodyM(ar)), if (b.governorate != null) Text(b.governorate!, style: AppText.helper(ar))])),
                ]),
                const SizedBox(height: T.s300),
                if (b.phone != null || b.whatsapp != null)
                  Row(children: [
                    if (b.phone != null) Expanded(child: AppButton(kind: AppButtonKind.secondary, icon: Icons.phone_outlined, label: context.t('اتصال', 'Call'), onPressed: () => launchUrl(Uri.parse('tel:${b.phone!.replaceAll(' ', '')}')))),
                    if (b.phone != null && b.whatsapp != null) const SizedBox(width: T.s200),
                    if (b.whatsapp != null) Expanded(child: AppButton(kind: AppButtonKind.secondary, icon: Icons.chat_bubble_outline, label: context.t('واتساب', 'WhatsApp'), onPressed: () => launchUrl(Uri.parse('https://wa.me/${b.whatsapp!.replaceAll(RegExp(r'[^0-9]'), '')}'), mode: LaunchMode.externalApplication))),
                  ]),
                if (b.phone != null || b.whatsapp != null) const SizedBox(height: T.s200),
                if (addr != null) AppButton(kind: AppButtonKind.secondary, icon: Icons.copy, label: context.t('نسخ العنوان', 'Copy address'), onPressed: () { Fmt.copy(addr); toast(context, context.t('تم نسخ العنوان', 'Address copied')); }),
                if (b.phone == null && b.whatsapp == null) Padding(padding: const EdgeInsets.only(top: T.s200), child: Text(context.t('تظهر أزرار الاتصال والاتجاهات عند توفر بيانات الاتصال والموقع.', 'Call and directions buttons appear when contact details and location are available.'), style: AppText.helper(ar))),
              ])),
              if (b.hours.isNotEmpty) ...[
                const DemoBadge(),
                SectionTitle(context.t('ساعات العمل', 'Opening hours')),
                ListGroup(children: [for (final h in b.hours) KvRow(ar ? h.$1 : h.$2, h.$3 ?? context.t('مغلق', 'Closed'), mono: h.$3 != null)]),
              ],
              SectionTitle(context.t('أطباء في هذا الفرع', 'Doctors at this branch')),
              LoadView<List<Doctor>>(
                load: context.watch<LoadCubit<List<Doctor>>>().state,
                onRetry: () => context.read<LoadCubit<List<Doctor>>>().load(),
                builder: (c, l) => l.isEmpty ? Text(c.t('لا أطباء لعرضهم.', 'No doctors to show.'), style: AppText.bodyS(ar)) : Column(children: [for (final d in l) DoctorCard(doctor: d, showProvider: false, onTap: () => pushIn(c, DoctorProfileScreen(doctor: d)))]),
              ),
            ])),
          ]),
        );
      }),
    );
  }
}
