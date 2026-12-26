import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';

/// Multi-line input that matches AppTextField's look (the shared field is
/// single-line only).
class DoctorTextArea extends StatelessWidget {
  const DoctorTextArea({
    super.key,
    required this.controller,
    required this.label,
    this.helper,
    this.minLines = 4,
    this.enabled = true,
  });

  final TextEditingController controller;
  final String label;
  final String? helper;
  final int minLines;
  final bool enabled;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(label, style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      TextField(
        controller: controller,
        enabled: enabled,
        minLines: minLines,
        maxLines: null,
        style: AppText.bodyM(ar),
        decoration: InputDecoration(
          filled: true,
          fillColor: T.surface,
          contentPadding: const EdgeInsets.all(T.s300),
          hintStyle: AppText.helper(ar),
          enabledBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(T.rM),
            borderSide: const BorderSide(color: T.borderInput),
          ),
          focusedBorder: OutlineInputBorder(
            borderRadius: BorderRadius.circular(T.rM),
            borderSide: const BorderSide(color: T.focusRing, width: 2),
          ),
        ),
      ),
      if (helper != null) ...[
        const SizedBox(height: T.s200),
        Text(helper!, style: AppText.helper(ar)),
      ],
    ]);
  }
}

/// Segmented choice for a small set of backend enum values.
class DoctorChoice<V> extends StatelessWidget {
  const DoctorChoice({
    super.key,
    required this.label,
    required this.values,
    required this.labels,
    required this.selected,
    required this.onChanged,
  });

  final String label;
  final List<V> values;
  final List<String> labels;
  final V selected;
  final ValueChanged<V> onChanged;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      Text(label, style: AppText.labelM(ar)),
      const SizedBox(height: T.s200),
      Wrap(
        spacing: T.s200,
        runSpacing: T.s200,
        children: [
          for (var i = 0; i < values.length; i++)
            Pill(labels[i],
                selected: values[i] == selected,
                onTap: () => onChanged(values[i])),
        ],
      ),
    ]);
  }
}
