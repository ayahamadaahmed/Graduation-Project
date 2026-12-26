import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';

/// S-04. "View what we saved" has nothing to show yet (no local cache).
class OfflineScreen extends StatelessWidget {
  const OfflineScreen({super.key, required this.onRetry});
  final VoidCallback onRetry;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      showBack: false,
      scroll: false,
      bottom: AppButton(
        kind: AppButtonKind.secondary,
        label: context.tr('offline.saved'),
        onPressed: () => ScaffoldMessenger.of(context).showSnackBar(
            SnackBar(content: Text(context.tr('saved.unavailable')))),
      ),
      body: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          const _IconCircle(icon: Icons.wifi_off_rounded),
          const SizedBox(height: T.s400),
          Text(context.tr('offline.title'),
              textAlign: TextAlign.center, style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text(context.tr('offline.body'),
              textAlign: TextAlign.center, style: AppText.bodyS(ar)),
          const SizedBox(height: T.s400),
          SizedBox(
            width: 180,
            child: AppButton(
              label: context.tr('retry'),
              icon: Icons.refresh,
              height: 48,
              onPressed: onRetry,
            ),
          ),
        ],
      ),
    );
  }
}

class _IconCircle extends StatelessWidget {
  const _IconCircle({required this.icon});
  final IconData icon;

  @override
  Widget build(BuildContext context) => Container(
        width: 76,
        height: 76,
        decoration: BoxDecoration(
          color: T.surface,
          shape: BoxShape.circle,
          border: Border.all(color: T.borderSubtle),
          boxShadow: T.elevation1,
        ),
        child: Icon(icon, size: 30, color: T.forest700),
      );
}
