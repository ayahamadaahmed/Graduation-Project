import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_repository.dart';
import '../widgets/doctor_kit.dart';

/// The staff inbox. GET /api/v1/notifications exists but its staff scope is
/// not documented, so this list is demo data behind the flag.
class InboxScreen extends StatelessWidget {
  const InboxScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final inbox = context.read<DoctorRepository>().inbox();
    return PageFrame(
      child: ListView(padding: screenPad, children: [
        Padding(
          padding: const EdgeInsets.only(top: T.s400, bottom: T.s300),
          child: Text(context.t('الوارد', 'Inbox'), style: AppText.titlePage(ar)),
        ),
        if (inbox.demo)
          DemoNote(text: context.t(
              'تنبيهات تجريبية: نطاق إشعارات الطاقم غير موثّق في الـ API بعد.',
              'Demo notifications: the staff notification scope is not documented in the API yet.')),
        for (final item in inbox.data)
          Padding(
            padding: const EdgeInsets.only(bottom: T.s300),
            child: AppCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Row(children: [
                  Expanded(
                      child: Text(item['title'] ?? '',
                          style: AppText.heading(ar),
                          maxLines: 1,
                          overflow: TextOverflow.ellipsis)),
                  Text(item['at'] ?? '', style: AppText.helper(ar)),
                ]),
                const SizedBox(height: 4),
                Text(item['body'] ?? '', style: AppText.bodyS(ar)),
              ]),
            ),
          ),
        const SizedBox(height: T.s600),
      ]),
    );
  }
}
