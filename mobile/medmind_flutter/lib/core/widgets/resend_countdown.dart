import 'dart:async';

import 'package:flutter/material.dart';

import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';

/// 60 s cooldown, then "Send a new code". Call [ResendCountdownState.restart]
/// via the key after a successful resend.
class ResendCountdown extends StatefulWidget {
  const ResendCountdown({super.key, required this.onResend, this.seconds = 60});
  final Future<void> Function() onResend;
  final int seconds;

  @override
  State<ResendCountdown> createState() => ResendCountdownState();
}

class ResendCountdownState extends State<ResendCountdown> {
  late int _left = widget.seconds;
  bool _sending = false;
  Timer? _t;

  @override
  void initState() {
    super.initState();
    _start();
  }

  void _start() {
    _t?.cancel();
    _left = widget.seconds;
    _t = Timer.periodic(const Duration(seconds: 1), (t) {
      if (!mounted) return;
      setState(() {
        if (_left > 0) _left--;
        if (_left == 0) t.cancel();
      });
    });
  }

  void restart() => setState(_start);

  @override
  void dispose() {
    _t?.cancel();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    if (_left > 0) {
      final m = (_left ~/ 60).toString();
      final s = (_left % 60).toString().padLeft(2, '0');
      return Semantics(
        liveRegion: true,
        child: Center(
          child: Text(
            context.tr('resend.in', {'t': '$m:$s'}),
            style: AppText.helper(ar),
          ),
        ),
      );
    }
    return OutlinedButton.icon(
      onPressed: _sending
          ? null
          : () async {
              setState(() => _sending = true);
              await widget.onResend();
              if (mounted) {
                setState(() => _sending = false);
                _start();
              }
            },
      style: OutlinedButton.styleFrom(
        minimumSize: const Size.fromHeight(52),
        foregroundColor: T.forest700,
        side: const BorderSide(color: T.borderDefault),
        shape: RoundedRectangleBorder(
            borderRadius: BorderRadius.circular(T.rM)),
      ),
      icon: const Icon(Icons.refresh, size: 18),
      label: Text(
          _sending ? context.tr('resend.sending') : context.tr('resend.now'),
          style: AppText.labelM(ar, T.forest700).copyWith(fontSize: 16)),
    );
  }
}
