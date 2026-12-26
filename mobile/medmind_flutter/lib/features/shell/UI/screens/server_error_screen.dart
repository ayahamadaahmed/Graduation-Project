import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/ambient_scaffold.dart';
import '../../../../core/widgets/app_button.dart';

/// S-05. Shows the X-Request-ID header (copyable) when the server sent one.
class ServerErrorScreen extends StatelessWidget {
  const ServerErrorScreen({super.key, required this.onRetry, this.requestId});
  final VoidCallback onRetry;
  final String? requestId;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AmbientScaffold(
      showBack: false,
      scroll: false,
      bottom: AppButton(label: context.tr('retry'), onPressed: onRetry),
      body: Column(
        mainAxisAlignment: MainAxisAlignment.center,
        children: [
          Container(
            width: 76,
            height: 76,
            decoration: BoxDecoration(
              color: T.surface,
              shape: BoxShape.circle,
              border: Border.all(color: T.borderSubtle),
            ),
            child: const Icon(Icons.warning_amber_rounded,
                size: 32, color: T.forest700),
          ),
          const SizedBox(height: T.s400),
          Text(context.tr('error.title'),
              textAlign: TextAlign.center, style: AppText.titleSection(ar)),
          const SizedBox(height: T.s200),
          Text(context.tr('error.body'),
              textAlign: TextAlign.center, style: AppText.bodyS(ar)),
          if (requestId != null) ...[
            const SizedBox(height: T.s500),
            Container(
              padding: const EdgeInsets.all(T.s400),
              decoration: BoxDecoration(
                color: T.surface,
                borderRadius: BorderRadius.circular(T.rL),
                border: Border.all(color: T.borderSubtle),
              ),
              child: Row(children: [
                Expanded(
                  child: Column(
                    crossAxisAlignment: CrossAxisAlignment.start,
                    children: [
                      Text(context.tr('request.id'),
                          style: AppText.helper(ar)),
                      const SizedBox(height: 2),
                      Directionality(
                        textDirection: TextDirection.ltr,
                        child: Text(requestId!, style: AppText.value()),
                      ),
                    ],
                  ),
                ),
                OutlinedButton.icon(
                  onPressed: () async {
                    await Clipboard.setData(ClipboardData(text: requestId!));
                    if (context.mounted) {
                      ScaffoldMessenger.of(context).showSnackBar(
                          SnackBar(content: Text(context.tr('copied'))));
                    }
                  },
                  icon: const Icon(Icons.copy_outlined, size: 16),
                  label: Text(context.tr('copy')),
                ),
              ]),
            ),
          ],
        ],
      ),
    );
  }
}
