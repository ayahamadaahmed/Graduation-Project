import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/doctor_models.dart';

/// Status wording and tone for the values the backend actually returns.
StatusPill doctorStatusPill(BuildContext c, String status) {
  final s = status.toLowerCase();
  String label;
  Tone tone;
  switch (s) {
    case 'confirmed':
    case 'signed':
    case 'released':
    case 'active':
    case 'accepted':
    case 'completed':
      label = c.t('مؤكَّد', 'Confirmed');
      tone = Tone.success;
      break;
    case 'pending':
    case 'provisional':
    case 'draft':
    case 'sent':
      label = c.t('قيد الانتظار', 'Pending');
      tone = Tone.accent;
      break;
    case 'cancelled':
    case 'no_show':
    case 'refuted':
    case 'rejected':
      label = c.t('ملغي', 'Cancelled');
      tone = Tone.neutral;
      break;
    default:
      label = status;
      tone = Tone.neutral;
  }
  switch (s) {
    case 'signed':
      label = c.t('موقّعة', 'Signed');
      break;
    case 'released':
      label = c.t('مُصدَرة', 'Released');
      break;
    case 'draft':
      label = c.t('مسوّدة', 'Draft');
      break;
    case 'sent':
      label = c.t('مُرسَلة', 'Sent');
      break;
    case 'accepted':
      label = c.t('مقبولة', 'Accepted');
      break;
    case 'completed':
      label = c.t('مكتمل', 'Completed');
      break;
    case 'cancelled':
      label = c.t('ملغي', 'Cancelled');
      break;
    case 'pending':
      label = c.t('قيد التأكيد', 'Awaiting confirmation');
      break;
  }
  return StatusPill(label, tone: tone);
}

/// Patient identity block used on the chart and the lookup results.
class PatientCard extends StatelessWidget {
  const PatientCard({super.key, required this.patient, this.onTap, this.trailing});
  final PatientRef patient;
  final VoidCallback? onTap;
  final Widget? trailing;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return AppCard(
      onTap: onTap,
      child: Row(children: [
        Avatar(patient.name.isEmpty ? '?' : _initials(patient.name)),
        const SizedBox(width: T.s300),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(patient.name, style: AppText.heading(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
            const SizedBox(height: 2),
            Text(
              [patient.code, patient.maskedNationalId, patient.phone]
                  .whereType<String>()
                  .where((e) => e.isNotEmpty)
                  .join(' · '),
              style: AppText.helper(ar),
              maxLines: 1,
              overflow: TextOverflow.ellipsis,
            ),
          ]),
        ),
        if (trailing != null) trailing!,
      ]),
    );
  }

  static String _initials(String name) {
    final parts = name.trim().split(RegExp(r'\s+'));
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first.characters.first;
    return '${parts.first.characters.first}${parts[1].characters.first}';
  }
}

/// One row of an untyped entry list (vitals, diagnoses, medication orders,
/// treatment plans). The spec lists these responses as plain objects, so the
/// card shows whatever label/value pairs it can find and never crashes on a
/// missing key.
class EntryCard extends StatelessWidget {
  const EntryCard({super.key, required this.entry, this.titleKeys, this.subtitleKeys});
  final Map<String, dynamic> entry;
  final List<String>? titleKeys;
  final List<String>? subtitleKeys;

  static const _defaultTitles = [
    'observation_type',
    'code',
    'medication_name',
    'title',
    'description',
    'name',
    'type',
  ];
  static const _defaultSubtitles = [
    'value',
    'unit',
    'dose',
    'frequency',
    'route',
    'description',
    'status',
    'plan_text',
    'instructions',
    'recorded_at',
    'created_at',
  ];

  String? _pick(List<String> keys) {
    for (final k in keys) {
      final v = entry[k];
      if (v == null) continue;
      final s = v.toString();
      if (s.isNotEmpty && s != 'null') return s;
    }
    return null;
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final title = _pick(titleKeys ?? _defaultTitles) ?? context.t('مدخل', 'Entry');
    final rest = <String>[];
    for (final k in (subtitleKeys ?? _defaultSubtitles)) {
      final v = entry[k];
      if (v == null) continue;
      final s = v.toString();
      if (s.isEmpty || s == 'null') continue;
      rest.add(s);
    }
    final created = entry['created_at']?.toString();
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
          Text(title.replaceAll('_', ' '), style: AppText.heading(ar)),
          if (rest.isNotEmpty) ...[
            const SizedBox(height: 4),
            Text(rest.join(' · '), style: AppText.bodyS(ar), maxLines: 2, overflow: TextOverflow.ellipsis),
          ],
          if (created != null && created.isNotEmpty && created != 'null') ...[
            const SizedBox(height: 4),
            Text(created.replaceFirst('T', ' '), style: AppText.helper(ar)),
          ],
        ]),
      ),
    );
  }
}

/// Small "this list is demo data" strip for screens with no endpoint yet.
class DemoNote extends StatelessWidget {
  const DemoNote({super.key, required this.text});
  final String text;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        const DemoBadge(),
        const SizedBox(width: T.s300),
        Expanded(child: Text(text, style: AppText.helper(ar))),
      ]),
    );
  }
}
