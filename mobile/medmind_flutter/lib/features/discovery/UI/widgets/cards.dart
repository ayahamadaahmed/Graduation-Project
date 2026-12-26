import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../../core/util/fmt.dart';
import '../../../../core/widgets/kit.dart';
import '../../data/discovery_models.dart';

String orgLabel(BuildContext c, String t) {
  switch (t) {
    case 'hospital': return c.t('مستشفى', 'Hospital');
    case 'clinic': return c.t('عيادة', 'Clinic');
    case 'laboratory': return c.t('معمل', 'Lab');
    default: return t;
  }
}

IconData orgIcon(String t) => t == 'hospital' ? Icons.local_hospital_outlined : (t == 'laboratory' ? Icons.science_outlined : Icons.home_work_outlined);

class DoctorCard extends StatelessWidget {
  const DoctorCard({super.key, required this.doctor, this.next, this.onTap, this.showProvider = true});
  final Doctor doctor;
  final Slot? next;
  final VoidCallback? onTap;
  final bool showProvider;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final d = doctor;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Column(children: [
          Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Avatar(d.initials(ar)),
            const SizedBox(width: T.s300),
            Expanded(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
                Text(d.name(ar), style: AppText.heading(ar)),
                Text('${d.specialty(ar)}${d.years != null ? ' · ${d.years} ${context.t('سنة خبرة', 'yrs')}' : ''}', style: AppText.bodyS(ar)),
                const SizedBox(height: T.s100),
                Wrap(spacing: T.s200, runSpacing: 4, children: [
                  StatusPill(orgLabel(context, d.orgType)),
                  if (d.accepting) StatusPill(context.t('يقبل مرضى جدد', 'New patients'), tone: Tone.success),
                ]),
              ]),
            ),
          ]),
          const Divider(height: T.s500, color: T.borderSubtle),
          Row(children: [
            Expanded(
              child: Text('${showProvider ? '${d.providerName} · ' : ''}${d.fee != null ? '${context.t('كشف', 'Fee')} ${Fmt.money(d.fee, ar)}' : ''}', style: AppText.bodyS(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
            ),
            if (next != null)
              Directionality(textDirection: TextDirection.ltr, child: Text('${Fmt.weekday(next!.date, ar)} ${next!.start}', style: AppText.value())),
          ]),
        ]),
      ),
    );
  }
}

class PlaceCard extends StatelessWidget {
  const PlaceCard({super.key, required this.provider, this.onTap});
  final Provider provider;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Row(children: [
          IconTile(orgIcon(provider.orgType)),
          const SizedBox(width: T.s300),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(provider.name, style: AppText.heading(ar)),
            const SizedBox(height: 4),
            StatusPill(orgLabel(context, provider.orgType)),
          ])),
          Icon(Directionality.of(context) == TextDirection.rtl ? Icons.chevron_left : Icons.chevron_right, color: T.textTertiary),
        ]),
      ),
    );
  }
}

class SlotCard extends StatelessWidget {
  const SlotCard({super.key, required this.slot, this.onTap});
  final Slot slot;
  final VoidCallback? onTap;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s300),
      child: AppCard(
        onTap: onTap,
        child: Row(children: [
          Container(
            width: 56,
            padding: const EdgeInsets.symmetric(vertical: T.s200),
            decoration: BoxDecoration(color: T.lime150, borderRadius: BorderRadius.circular(T.rM)),
            child: Column(children: [
              Text(Fmt.weekday(slot.date, ar), style: AppText.labelS(ar)),
              Text('${slot.date.day}', style: AppText.titleSection(ar)),
            ]),
          ),
          const SizedBox(width: T.s300),
          Expanded(child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(slot.doctor(ar) ?? slot.providerName, style: AppText.heading(ar)),
            Text('${slot.providerName} · ${slot.branch(ar)}', style: AppText.bodyS(ar), maxLines: 1, overflow: TextOverflow.ellipsis),
          ])),
          Directionality(textDirection: TextDirection.ltr, child: Text(slot.start, style: AppText.value())),
        ]),
      ),
    );
  }
}

/// Read-only looking search field; tap opens typing.
class SearchField extends StatelessWidget {
  const SearchField({super.key, this.controller, this.hint, this.onSubmitted, this.onTap, this.readOnly = false, this.autofocus = false});
  final TextEditingController? controller;
  final String? hint;
  final ValueChanged<String>? onSubmitted;
  final VoidCallback? onTap;
  final bool readOnly, autofocus;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return TextField(
      controller: controller,
      readOnly: readOnly,
      autofocus: autofocus,
      onTap: onTap,
      onSubmitted: onSubmitted,
      textInputAction: TextInputAction.search,
      style: AppText.input(ar),
      decoration: InputDecoration(
        hintText: hint,
        hintStyle: AppText.input(ar).copyWith(color: T.textDisabled),
        suffixIcon: const Icon(Icons.search, color: T.textSecondary),
        filled: true,
        fillColor: T.surface,
        contentPadding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
        enabledBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(T.rL), borderSide: const BorderSide(color: T.borderInput)),
        focusedBorder: OutlineInputBorder(borderRadius: BorderRadius.circular(T.rL), borderSide: const BorderSide(color: T.focusRing, width: 2)),
      ),
    );
  }
}
