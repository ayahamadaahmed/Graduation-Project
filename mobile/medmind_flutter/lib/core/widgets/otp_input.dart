import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../theme/app_theme.dart';
import '../theme/tokens.dart';

/// Six visual cells over ONE hidden input (paste and SMS autofill work).
/// Always LTR. Cells: 46 x 56.
class OtpInput extends StatefulWidget {
  const OtpInput({
    super.key,
    required this.controller,
    this.error = false,
    this.enabled = true,
    this.onCompleted,
    this.onChanged,
  });

  final TextEditingController controller;
  final bool error;
  final bool enabled;
  final VoidCallback? onCompleted;
  final VoidCallback? onChanged;

  @override
  State<OtpInput> createState() => _OtpInputState();
}

class _OtpInputState extends State<OtpInput> {
  final _focus = FocusNode();

  @override
  void initState() {
    super.initState();
    widget.controller.addListener(_rebuild);
    _focus.addListener(_rebuild);
  }

  void _rebuild() {
    if (mounted) setState(() {});
  }

  @override
  void dispose() {
    widget.controller.removeListener(_rebuild);
    _focus.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final text = widget.controller.text;
    return Directionality(
      textDirection: TextDirection.ltr,
      child: GestureDetector(
        onTap: widget.enabled ? () => _focus.requestFocus() : null,
        behavior: HitTestBehavior.opaque,
        child: Stack(
          children: [
            Row(
              mainAxisAlignment: MainAxisAlignment.spaceBetween,
              children: List.generate(6, (i) {
                final filled = i < text.length;
                final active = _focus.hasFocus &&
                    i == (text.length >= 6 ? 5 : text.length);
                final color = widget.error
                    ? T.error
                    : active
                        ? T.forest500
                        : T.borderInput;
                return AnimatedContainer(
                  duration: T.dQuick,
                  width: 46,
                  height: 56,
                  alignment: Alignment.center,
                  decoration: BoxDecoration(
                    color: widget.enabled ? T.surface : T.sunken,
                    borderRadius: BorderRadius.circular(T.rM),
                    border: Border.all(
                        color: color, width: (active || widget.error) ? 2 : 1),
                  ),
                  child: Text(
                    filled ? text[i] : '',
                    style: AppText.value().copyWith(fontSize: 24),
                  ),
                );
              }),
            ),
            // The real input, invisible but focusable.
            Positioned.fill(
              child: Opacity(
                opacity: 0,
                child: TextField(
                  controller: widget.controller,
                  focusNode: _focus,
                  enabled: widget.enabled,
                  keyboardType: TextInputType.number,
                  maxLength: 6,
                  autofillHints: const [AutofillHints.oneTimeCode],
                  inputFormatters: [
                    FilteringTextInputFormatter.digitsOnly,
                  ],
                  onChanged: (v) {
                    widget.onChanged?.call();
                    if (v.length == 6) widget.onCompleted?.call();
                  },
                  decoration: const InputDecoration(counterText: ''),
                ),
              ),
            ),
          ],
        ),
      ),
    );
  }
}
