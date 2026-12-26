import 'package:flutter/material.dart';

import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';

enum BannerKind { info, warning, error, success }

class StatusBanner extends StatelessWidget {
  const StatusBanner({
    super.key,
    required this.kind,
    required this.title,
    this.body,
  });
  final BannerKind kind;
  final String title;
  final String? body;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    late final Color fg, bg;
    late final IconData icon;
    switch (kind) {
      case BannerKind.info:
        fg = T.info;
        bg = T.infoBg;
        icon = Icons.info_outline;
      case BannerKind.warning:
        fg = T.warning;
        bg = T.warningBg;
        icon = Icons.warning_amber_rounded;
      case BannerKind.error:
        fg = T.error;
        bg = T.errorBg;
        icon = Icons.warning_amber_rounded;
      case BannerKind.success:
        fg = T.success;
        bg = T.successBg;
        icon = Icons.check_circle_outline;
    }
    return Semantics(
      liveRegion: kind == BannerKind.error,
      child: Container(
        padding: const EdgeInsets.all(T.s400),
        decoration: BoxDecoration(
          color: bg,
          borderRadius: BorderRadius.circular(T.rL),
        ),
        child: Row(
          crossAxisAlignment: CrossAxisAlignment.start,
          children: [
            Icon(icon, size: 22, color: fg),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(
                crossAxisAlignment: CrossAxisAlignment.start,
                children: [
                  Text(title, style: AppText.labelM(ar, fg).copyWith(fontSize: 15)),
                  if (body != null) ...[
                    const SizedBox(height: 4),
                    Text(body!, style: AppText.bodyS(ar, T.textSecondary)),
                  ],
                ],
              ),
            ),
          ],
        ),
      ),
    );
  }
}
