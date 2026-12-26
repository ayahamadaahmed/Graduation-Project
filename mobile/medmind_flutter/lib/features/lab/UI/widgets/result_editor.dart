import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/app_text_field.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';

/// The four value fields plus the lab flag for one analyte row, with their
/// controllers. Rows are never pre-filled: the lab types what it issued.
class ResultRowFields {
  final test = TextEditingController();
  final value = TextEditingController();
  final unit = TextEditingController();
  final range = TextEditingController();
  String flag = '';

  ResultRowFields();

  factory ResultRowFields.from(AnalyteRow row) => ResultRowFields()
    ..test.text = row.test
    ..value.text = row.value
    ..unit.text = row.unit
    ..range.text = row.range
    ..flag = row.flag;

  AnalyteRow toRow() => AnalyteRow(
        test: test.text,
        value: value.text,
        unit: unit.text,
        range: range.text,
        flag: flag,
      );

  void dispose() {
    test.dispose();
    value.dispose();
    unit.dispose();
    range.dispose();
  }
}

/// L-06 · the analyte editor used by result entry and by a draft that was
/// returned for correction.
class ResultEditor extends StatelessWidget {
  const ResultEditor({
    super.key,
    required this.rows,
    required this.errors,
    required this.enabled,
    required this.onAdd,
    required this.onRemove,
    required this.onChanged,
  });

  final List<ResultRowFields> rows;
  final List<RowError> errors;
  final bool enabled;
  final VoidCallback onAdd;
  final void Function(int index) onRemove;

  /// Called whenever a field changes so the screen can clear or re-check its
  /// errors.
  final VoidCallback onChanged;

  RowError? _errorFor(int row, String field) {
    for (final e in errors) {
      if (e.row == row && e.field == field) return e;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      for (var i = 0; i < rows.length; i++) ...[
        AppCard(
          child: Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Row(children: [
              Expanded(
                child: Text(context.t('المكوّن ${i + 1}', 'Analyte ${i + 1}'),
                    style: AppText.labelM(ar)),
              ),
              if (enabled)
                MiniButton(context.t('حذف', 'Remove'),
                    kind: MiniButtonKind.ghost, onTap: () => onRemove(i)),
            ]),
            const SizedBox(height: T.s200),
            AppTextField(
              controller: rows[i].test,
              label: context.t('المكوّن', 'Analyte'),
              enabled: enabled,
              errorText: _errText(context, _errorFor(i, 'test')),
              onChanged: (_) => onChanged(),
            ),
            const SizedBox(height: T.s300),
            AppTextField(
              controller: rows[i].value,
              label: context.t('القيمة', 'Value'),
              mono: true,
              enabled: enabled,
              errorText: _errText(context, _errorFor(i, 'value')),
              onChanged: (_) => onChanged(),
            ),
            const SizedBox(height: T.s300),
            AppTextField(
              controller: rows[i].unit,
              label: context.t('الوحدة', 'Unit'),
              mono: true,
              enabled: enabled,
              errorText: _errText(context, _errorFor(i, 'unit')),
              onChanged: (_) => onChanged(),
            ),
            const SizedBox(height: T.s300),
            AppTextField(
              controller: rows[i].range,
              label: context.t('المدى المرجعي (كما صدر)', 'Reference range (as issued)'),
              mono: true,
              enabled: enabled,
              errorText: _errText(context, _errorFor(i, 'range')),
              onChanged: (_) => onChanged(),
            ),
            const SizedBox(height: T.s300),
            Text(context.t('الرمز (قائمة المعمل)', 'Flag (lab code)'),
                style: AppText.labelM(ar)),
            const SizedBox(height: T.s200),
            Wrap(spacing: T.s200, runSpacing: T.s200, children: [
              for (final f in flagCodes)
                Pill(f.isEmpty ? context.t('بدون', 'None') : f,
                    selected: rows[i].flag == f,
                    onTap: enabled
                        ? () {
                            rows[i].flag = f;
                            onChanged();
                          }
                        : null),
            ]),
          ]),
        ),
        const SizedBox(height: T.s300),
      ],
      if (enabled)
        Align(
          alignment: AlignmentDirectional.centerStart,
          child: MiniButton(context.t('إضافة مكوّن', 'Add analyte'),
              icon: Icons.add, onTap: onAdd),
        ),
      if (errors.any((e) => e.row == -1)) ...[
        const SizedBox(height: T.s200),
        Text(rowErrorText(errors.firstWhere((e) => e.row == -1).code, ar),
            style: AppText.bodyS(ar, T.error)),
      ],
    ]);
  }

  String? _errText(BuildContext context, RowError? e) =>
      e == null ? null : rowErrorText(e.code, context.isAr);
}

/// The form's error list as a one-line summary for the top of the screen.
String? resultFormError(List<RowError> errors, bool ar) {
  for (final e in errors) {
    if (e.row == -1) return rowErrorText(e.code, ar);
  }
  if (errors.isNotEmpty) return labErrorText('invalid-results', ar);
  return null;
}
