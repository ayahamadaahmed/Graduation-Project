import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/status_banner.dart';

/// S-07. Legal texts are drafts pending legal review (DEC-13).
class AboutScreen extends StatelessWidget {
  const AboutScreen({super.key});

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final rows = [
      (Icons.description_outlined, 'about.terms', 'about.draft'),
      (Icons.shield_outlined, 'about.privacy', 'about.draft'),
      (Icons.check, 'about.consent', null),
      (Icons.info_outline, 'about.disclaimer', 'about.disclaimer.sub'),
      (Icons.article_outlined, 'about.licenses', null),
    ];
    return AmbientScaffold(
      title: context.tr('about.title'),
      bottom: Row(children: [
        Text('${context.tr('version')} ', style: AppText.helper(ar)),
        Directionality(
          textDirection: TextDirection.ltr,
          child: Text('1.0.0 (100)', style: AppText.unit()),
        ),
      ]),
      body: Column(
        crossAxisAlignment: CrossAxisAlignment.stretch,
        children: [
          const SizedBox(height: T.s200),
          StatusBanner(
            kind: BannerKind.warning,
            title: context.tr('about.emergency.title'),
            body: context.tr('about.emergency.body'),
          ),
          const SizedBox(height: T.s400),
          Container(
            decoration: BoxDecoration(
              color: T.surface,
              borderRadius: BorderRadius.circular(T.rXl),
              border: Border.all(color: T.borderSubtle),
            ),
            child: Column(children: [
              for (var i = 0; i < rows.length; i++) ...[
                ListTile(
                  minVerticalPadding: 14,
                  leading: Container(
                    width: 40,
                    height: 40,
                    decoration: BoxDecoration(
                        color: T.sunken,
                        borderRadius: BorderRadius.circular(T.rM)),
                    child: Icon(rows[i].$1, size: 20, color: T.forest700),
                  ),
                  title: Text(context.tr(rows[i].$2),
                      style: AppText.labelM(ar).copyWith(fontSize: 15)),
                  subtitle: rows[i].$3 == null
                      ? null
                      : Text(context.tr(rows[i].$3!),
                          style: AppText.helper(ar)),
                  trailing: Icon(
                      ar ? Icons.chevron_left : Icons.chevron_right,
                      color: T.textTertiary),
                  onTap: () => ScaffoldMessenger.of(context).showSnackBar(
                      SnackBar(content: Text(context.tr('about.draft.body')))),
                ),
                if (i < rows.length - 1)
                  const Divider(height: 1, color: T.borderSubtle),
              ],
            ]),
          ),
        ],
      ),
    );
  }
}
