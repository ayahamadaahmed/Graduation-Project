import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_models.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';

/// D-12. Referrals this doctor sent, newest first.
class ReferralsScreen extends StatefulWidget {
  const ReferralsScreen({super.key});
  @override
  State<ReferralsScreen> createState() => _State();
}

class _State extends State<ReferralsScreen> {
  late final LoadCubit<List<ReferralItem>> _cubit = LoadCubit<List<ReferralItem>>(
      () async => context.read<DoctorRepository>().referrals());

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
        AppTopBar(title: context.t('الإحالات المُرسَلة', 'Referrals sent')),
        Expanded(
          child: BlocProvider.value(
            value: _cubit,
            child: BlocBuilder<LoadCubit<List<ReferralItem>>, Load<List<ReferralItem>>>(
              builder: (context, load) => LoadView<List<ReferralItem>>(
                load: load,
                onRetry: () => _cubit.load(),
                builder: (context, items) => ListView(padding: screenPad, children: [
                  const SizedBox(height: T.s300),
                  if (load.demo)
                    DemoNote(text: context.t(
                        'قائمة تجريبية: تعذّر الوصول إلى الإحالات الحقيقية.',
                        'Demo list: the real referrals could not be loaded.')),
                  if (items.isEmpty)
                    EmptyState(
                        icon: Icons.send_outlined,
                        title: context.t('لا إحالات', 'No referrals'),
                        body: context.t('أنشئ إحالة من شاشة الطلب.',
                            'Create one from the order screen.'))
                  else
                    for (final r in items)
                      Padding(
                        padding: const EdgeInsets.only(bottom: T.s300),
                        child: AppCard(
                          child: Column(
                              crossAxisAlignment: CrossAxisAlignment.start,
                              children: [
                                Row(children: [
                                  Expanded(
                                      child: Text(r.destinationProviderId,
                                          style: AppText.heading(ar),
                                          maxLines: 1,
                                          overflow: TextOverflow.ellipsis)),
                                  doctorStatusPill(context, r.status),
                                ]),
                                const SizedBox(height: T.s200),
                                if (r.authorizationReference != null)
                                  KvRow(context.t('التصريح', 'Authorisation'),
                                      r.authorizationReference, mono: true),
                                KvRow(context.t('الطلب', 'Service request'),
                                    r.serviceRequestId, mono: true),
                                if (Fmt.dateTime(r.createdAt) != null)
                                  KvRow(context.t('التاريخ', 'Date'),
                                      Fmt.dayMonth(Fmt.dateTime(r.createdAt)!, ar)),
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
