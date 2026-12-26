import 'package:flutter/material.dart';
import 'package:flutter/services.dart';

import '../l10n/l10n.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';

/// Text field per spec: visible label above, 52 high, radius 12, helper and
/// error text below (error uses an icon, never colour alone). IDs, phones
/// and codes render LTR in Plex Mono.
class AppTextField extends StatefulWidget {
  const AppTextField({
    super.key,
    required this.controller,
    required this.label,
    this.helper,
    this.errorText,
    this.obscure = false,
    this.mono = false,
    this.digitsOnly = false,
    this.maxLength,
    this.keyboardType,
    this.textInputAction,
    this.onSubmitted,
    this.onChanged,
    this.readOnly = false,
    this.enabled = true,
    this.required = false,
    this.focusNode,
    this.autofillHints,
  });

  final TextEditingController controller;
  final String label;
  final String? helper;
  final String? errorText;
  final bool obscure;
  final bool mono;
  final bool digitsOnly;
  final int? maxLength;
  final TextInputType? keyboardType;
  final TextInputAction? textInputAction;
  final VoidCallback? onSubmitted;
  final ValueChanged<String>? onChanged;
  final bool readOnly;
  final bool enabled;
  final bool required;
  final FocusNode? focusNode;
  final Iterable<String>? autofillHints;

  @override
  State<AppTextField> createState() => _AppTextFieldState();
}

class _AppTextFieldState extends State<AppTextField> {
  late bool _hidden = widget.obscure;
  late final FocusNode _node = widget.focusNode ?? FocusNode();
  bool _focused = false;

  @override
  void initState() {
    super.initState();
    _node.addListener(() {
      if (mounted) setState(() => _focused = _node.hasFocus);
    });
  }

  @override
  void dispose() {
    if (widget.focusNode == null) _node.dispose();
    super.dispose();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final hasError = widget.errorText != null;
    final dim = widget.readOnly || !widget.enabled;
    final borderColor = hasError
        ? T.error
        : _focused
            ? T.forest700
            : T.borderInput;
    final fieldStyle = widget.mono
        ? AppText.value().copyWith(fontSize: 16)
        : AppText.input(ar);

    return Column(
      crossAxisAlignment: CrossAxisAlignment.start,
      children: [
        Padding(
          padding: const EdgeInsets.only(bottom: 6),
          child: Text(
            widget.required ? '${widget.label} *' : widget.label,
            style: AppText.labelM(ar),
          ),
        ),
        AnimatedContainer(
          duration: T.dQuick,
          height: 52,
          decoration: BoxDecoration(
            color: dim ? T.sunken : T.surface,
            borderRadius: BorderRadius.circular(T.rM),
            border: Border.all(
                color: borderColor, width: (_focused || hasError) ? 2 : 1),
          ),
          padding: const EdgeInsetsDirectional.only(start: T.s400, end: 4),
          child: Row(children: [
            Expanded(
              child: TextField(
                controller: widget.controller,
                focusNode: _node,
                enabled: widget.enabled,
                readOnly: widget.readOnly,
                obscureText: _hidden,
                obscuringCharacter: '•',
                maxLength: widget.maxLength,
                keyboardType: widget.keyboardType,
                textInputAction: widget.textInputAction,
                autofillHints: widget.autofillHints,
                onChanged: widget.onChanged,
                onSubmitted: (_) => widget.onSubmitted?.call(),
                style: fieldStyle,
                textDirection:
                    (widget.mono || widget.digitsOnly || widget.obscure)
                        ? TextDirection.ltr
                        : null,
                textAlign: (widget.mono || widget.digitsOnly || widget.obscure)
                    ? (ar ? TextAlign.right : TextAlign.left)
                    : TextAlign.start,
                inputFormatters: [
                  if (widget.digitsOnly)
                    FilteringTextInputFormatter.allow(RegExp(r'[0-9٠-٩]')),
                ],
                decoration: const InputDecoration(
                  border: InputBorder.none,
                  counterText: '',
                  isCollapsed: true,
                  contentPadding: EdgeInsets.zero,
                ),
              ),
            ),
            if (widget.obscure)
              IconButton(
                tooltip: _hidden
                    ? context.tr('password.show')
                    : context.tr('password.hide'),
                onPressed: () => setState(() => _hidden = !_hidden),
                constraints: const BoxConstraints(minWidth: 44, minHeight: 44),
                icon: Icon(
                  _hidden
                      ? Icons.visibility_outlined
                      : Icons.visibility_off_outlined,
                  size: 20,
                  color: T.textTertiary,
                ),
              ),
          ]),
        ),
        if (hasError)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Row(children: [
              const Icon(Icons.error_outline, size: 15, color: T.error),
              const SizedBox(width: 6),
              Expanded(
                child: Text(widget.errorText!,
                    style: AppText.helper(ar, T.error)),
              ),
            ]),
          )
        else if (widget.helper != null)
          Padding(
            padding: const EdgeInsets.only(top: 6),
            child: Text(widget.helper!, style: AppText.helper(ar)),
          ),
      ],
    );
  }
}
