import 'package:flutter/material.dart';

import '../l10n/l10n.dart';
import '../network/api_exception.dart';
import '../state/load_cubit.dart';
import '../theme/app_theme.dart';
import '../theme/tokens.dart';
import 'ambient_scaffold.dart';
import 'app_button.dart';
import 'round_back_button.dart';

/// Shared building blocks for the patient screens (cards, rows, pills,
/// tabs, states). Everything uses tokens.json values.

/// Pushes inside the current tab (tab bar stays visible).
Future<R?> pushIn<R>(BuildContext context, Widget page) =>
    Navigator.of(context).push<R>(MaterialPageRoute(builder: (_) => page));

/// Pushes over the tab bar (full screen flows).
Future<R?> pushFull<R>(BuildContext context, Widget page) =>
    Navigator.of(context, rootNavigator: true)
        .push<R>(MaterialPageRoute(builder: (_) => page));

void toast(BuildContext context, String msg) {
  ScaffoldMessenger.of(context)
    ..hideCurrentSnackBar()
    ..showSnackBar(SnackBar(
      content: Text(msg),
      behavior: SnackBarBehavior.floating,
      backgroundColor: T.forest900,
    ));
}

class AppCard extends StatelessWidget {
  const AppCard({super.key, required this.child, this.padding = const EdgeInsets.all(T.s400), this.radius = T.rXl, this.onTap, this.color = T.surface});
  final Widget child;
  final EdgeInsetsGeometry padding;
  final double radius;
  final VoidCallback? onTap;
  final Color color;

  @override
  Widget build(BuildContext context) {
    final box = Container(
      padding: padding,
      decoration: BoxDecoration(
        color: color,
        borderRadius: BorderRadius.circular(radius),
        border: Border.all(color: T.borderSubtle),
        boxShadow: T.elevation1,
      ),
      child: child,
    );
    if (onTap == null) return box;
    return Material(
      color: Colors.transparent,
      child: InkWell(borderRadius: BorderRadius.circular(radius), onTap: onTap, child: box),
    );
  }
}

/// Card whose children are separated by hairlines.
class ListGroup extends StatelessWidget {
  const ListGroup({super.key, required this.children, this.padding = EdgeInsets.zero});
  final List<Widget> children;
  final EdgeInsetsGeometry padding;

  @override
  Widget build(BuildContext context) {
    final rows = <Widget>[];
    for (var i = 0; i < children.length; i++) {
      if (i > 0) rows.add(const Divider(height: 1, thickness: 1, color: T.borderSubtle));
      rows.add(children[i]);
    }
    return AppCard(padding: padding, child: Column(children: rows));
  }
}

class IconTile extends StatelessWidget {
  const IconTile(this.icon, {super.key, this.bg = T.lime150, this.fg = T.forest700, this.size = 44});
  final IconData icon;
  final Color bg, fg;
  final double size;
  @override
  Widget build(BuildContext context) => Container(
        width: size,
        height: size,
        decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(T.rM)),
        child: Icon(icon, size: 22, color: fg),
      );
}

/// Row: icon tile, title + subtitle, chevron (mirrors in RTL).
class NavRow extends StatelessWidget {
  const NavRow({super.key, required this.title, this.subtitle, this.icon, this.onTap, this.trailing, this.leadingIconBg = T.lime150, this.iconFg = T.forest700, this.chevron = true});
  final String title;
  final String? subtitle;
  final IconData? icon;
  final VoidCallback? onTap;
  final Widget? trailing;
  final Color leadingIconBg, iconFg;
  final bool chevron;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final rtl = Directionality.of(context) == TextDirection.rtl;
    return InkWell(
      onTap: onTap,
      child: Padding(
        padding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
        child: Row(children: [
          if (icon != null) ...[IconTile(icon!, bg: leadingIconBg, fg: iconFg), const SizedBox(width: T.s300)],
          Expanded(
            child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
              Text(title, style: AppText.bodyM(ar)),
              if (subtitle != null) Text(subtitle!, style: AppText.helper(ar)),
            ]),
          ),
          if (trailing != null) ...[trailing!, const SizedBox(width: T.s200)],
          if (chevron && onTap != null) Icon(rtl ? Icons.chevron_left : Icons.chevron_right, color: T.textTertiary),
        ]),
      ),
    );
  }
}

/// Label on one side, value on the other (summary tables).
class KvRow extends StatelessWidget {
  const KvRow(this.k, this.v, {super.key, this.mono = false, this.widget});
  final String k;
  final String? v;
  final bool mono;
  final Widget? widget;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s300),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(width: 92, child: Text(k, style: AppText.bodyS(ar))),
        const SizedBox(width: T.s200),
        Expanded(
          child: Align(
            alignment: AlignmentDirectional.centerEnd,
            child: widget ??
                (mono
                    ? Directionality(textDirection: TextDirection.ltr, child: Text(v ?? '', style: AppText.value()))
                    : Text(v ?? '', textAlign: TextAlign.end, style: AppText.labelM(ar))),
          ),
        ),
      ]),
    );
  }
}

class SectionTitle extends StatelessWidget {
  const SectionTitle(this.text, {super.key, this.action, this.onAction});
  final String text;
  final String? action;
  final VoidCallback? onAction;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(top: T.s500, bottom: T.s200),
      child: Row(children: [
        Expanded(child: Text(text, style: AppText.heading(ar))),
        if (action != null)
          InkWell(onTap: onAction, child: Padding(padding: const EdgeInsets.all(T.s100), child: Text(action!, style: AppText.labelM(ar, T.forest700)))),
      ]),
    );
  }
}

/// Filter / choice pill. Selected = forest outline on forest-50.
class Pill extends StatelessWidget {
  const Pill(this.label, {super.key, this.selected = false, this.onTap, this.icon});
  final String label;
  final bool selected;
  final VoidCallback? onTap;
  final IconData? icon;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Semantics(
      button: true,
      selected: selected,
      child: InkWell(
        borderRadius: BorderRadius.circular(999),
        onTap: onTap,
        child: AnimatedContainer(
          duration: T.dQuick,
          constraints: const BoxConstraints(minHeight: 40),
          padding: const EdgeInsets.symmetric(horizontal: T.s400, vertical: T.s200),
          decoration: BoxDecoration(
            color: selected ? T.forest50 : T.surface,
            borderRadius: BorderRadius.circular(999),
            border: Border.all(color: selected ? T.forest700 : T.borderInput, width: selected ? 1.5 : 1),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (icon != null) ...[Icon(icon, size: 16, color: selected ? T.forest700 : T.textSecondary), const SizedBox(width: 6)],
            Text(label, style: AppText.labelM(ar, selected ? T.forest800 : T.textPrimary)),
          ]),
        ),
      ),
    );
  }
}

enum Tone { neutral, success, warning, error, info, accent }

/// Small status tag. Colour is never the only signal: always text, optional icon.
class StatusPill extends StatelessWidget {
  const StatusPill(this.label, {super.key, this.tone = Tone.neutral, this.icon});
  final String label;
  final Tone tone;
  final IconData? icon;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    late Color bg, fg;
    switch (tone) {
      case Tone.success: bg = T.successBg; fg = T.success; break;
      case Tone.warning: bg = T.warningBg; fg = T.warning; break;
      case Tone.error: bg = T.errorBg; fg = T.error; break;
      case Tone.info: bg = T.infoBg; fg = T.info; break;
      case Tone.accent: bg = T.terra50; fg = T.terra700; break;
      case Tone.neutral: bg = T.lime150; fg = T.forest800; break;
    }
    return Container(
      padding: const EdgeInsets.symmetric(horizontal: T.s200, vertical: 3),
      decoration: BoxDecoration(color: bg, borderRadius: BorderRadius.circular(999)),
      child: Row(mainAxisSize: MainAxisSize.min, children: [
        if (icon != null) ...[Icon(icon, size: 13, color: fg), const SizedBox(width: 4)],
        Text(label, style: AppText.labelS(ar, fg).copyWith(fontWeight: FontWeight.w600)),
      ]),
    );
  }
}

/// Segmented control (3 tabs on a sunken track).
class SegmentTabs extends StatelessWidget {
  const SegmentTabs({super.key, required this.labels, required this.index, required this.onChanged});
  final List<String> labels;
  final int index;
  final ValueChanged<int> onChanged;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Container(
      padding: const EdgeInsets.all(4),
      decoration: BoxDecoration(color: T.lime150, borderRadius: BorderRadius.circular(T.rM)),
      child: Row(children: [
        for (var i = 0; i < labels.length; i++)
          Expanded(
            child: GestureDetector(
              behavior: HitTestBehavior.opaque,
              onTap: () => onChanged(i),
              child: AnimatedContainer(
                duration: T.dQuick,
                height: 40,
                alignment: Alignment.center,
                decoration: BoxDecoration(
                  color: i == index ? T.surface : Colors.transparent,
                  borderRadius: BorderRadius.circular(T.rS),
                  boxShadow: i == index ? T.elevation1 : null,
                ),
                child: Text(labels[i], style: AppText.labelM(ar, i == index ? T.textPrimary : T.textSecondary).copyWith(fontWeight: i == index ? FontWeight.w700 : FontWeight.w500)),
              ),
            ),
          ),
      ]),
    );
  }
}

/// Underlined text tabs (profile pages).
class UnderlineTabs extends StatelessWidget {
  const UnderlineTabs({super.key, required this.labels, required this.index, required this.onChanged});
  final List<String> labels;
  final int index;
  final ValueChanged<int> onChanged;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Container(
      decoration: const BoxDecoration(border: Border(bottom: BorderSide(color: T.borderSubtle))),
      child: SingleChildScrollView(
        scrollDirection: Axis.horizontal,
        child: Row(children: [
          for (var i = 0; i < labels.length; i++)
            InkWell(
              onTap: () => onChanged(i),
              child: Container(
                padding: const EdgeInsets.symmetric(horizontal: T.s300, vertical: T.s300),
                decoration: BoxDecoration(border: Border(bottom: BorderSide(color: i == index ? T.forest700 : Colors.transparent, width: 2))),
                child: Text(labels[i], style: AppText.labelM(ar, i == index ? T.textPrimary : T.textSecondary).copyWith(fontWeight: i == index ? FontWeight.w700 : FontWeight.w500)),
              ),
            ),
        ]),
      ),
    );
  }
}

/// Header used by every screen: back button, title (+ subtitle), actions.
class AppTopBar extends StatelessWidget {
  const AppTopBar({super.key, this.title, this.subtitle, this.showBack = true, this.actions = const [], this.large = false, this.onDark = false});
  final String? title, subtitle;
  final bool showBack, large, onDark;
  final List<Widget> actions;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final tc = onDark ? T.textOnFocusPrimary : T.textPrimary;
    return Padding(
      padding: const EdgeInsets.fromLTRB(T.s500, T.s300, T.s500, T.s200),
      child: Row(crossAxisAlignment: CrossAxisAlignment.center, children: [
        if (showBack) ...[RoundBackButton(onDark: onDark), const SizedBox(width: T.s300)],
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, mainAxisSize: MainAxisSize.min, children: [
            if (title != null) Text(title!, style: large ? AppText.titlePage(ar, tc) : AppText.titleSection(ar, tc), maxLines: 2, overflow: TextOverflow.ellipsis),
            if (subtitle != null) Text(subtitle!, style: AppText.bodyS(ar, onDark ? T.textOnFocusSecondary : T.textSecondary)),
          ]),
        ),
        for (final a in actions) Padding(padding: const EdgeInsetsDirectional.only(start: T.s200), child: a),
      ]),
    );
  }
}

class RoundIconButton extends StatelessWidget {
  const RoundIconButton(this.icon, {super.key, required this.onTap, this.label, this.onDark = false, this.dot = false});
  final IconData icon;
  final VoidCallback onTap;
  final String? label;
  final bool onDark, dot;
  @override
  Widget build(BuildContext context) {
    return Semantics(
      button: true,
      label: label,
      child: InkWell(
        borderRadius: BorderRadius.circular(T.rM),
        onTap: onTap,
        child: Stack(clipBehavior: Clip.none, children: [
          Container(
            width: 44,
            height: 44,
            decoration: BoxDecoration(
              color: onDark ? Colors.white.withValues(alpha: .12) : T.surface,
              borderRadius: BorderRadius.circular(T.rM),
              border: Border.all(color: onDark ? Colors.white.withValues(alpha: .18) : T.borderSubtle),
              boxShadow: onDark ? null : T.elevation1,
            ),
            child: Icon(icon, size: 21, color: onDark ? T.textOnFocusPrimary : T.textPrimary),
          ),
          if (dot) Positioned(top: 8, right: 8, child: Container(width: 8, height: 8, decoration: const BoxDecoration(color: T.terra500, shape: BoxShape.circle))),
        ]),
      ),
    );
  }
}

/// Screen frame without the fixed title bar of AmbientScaffold: lets each
/// screen place its own header (including a forest header band).
class PageFrame extends StatelessWidget {
  const PageFrame({super.key, required this.child, this.bottom, this.fullBleedTop = false});
  final Widget child;
  final Widget? bottom;
  final bool fullBleedTop;
  @override
  Widget build(BuildContext context) {
    return Scaffold(
      backgroundColor: T.bgPrimary,
      body: AmbientBackground(
        child: SafeArea(
          top: !fullBleedTop,
          bottom: bottom == null,
          child: Column(children: [
            Expanded(child: child),
            if (bottom != null) BottomBar(child: bottom!),
          ]),
        ),
      ),
    );
  }
}

class BottomBar extends StatelessWidget {
  const BottomBar({super.key, required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) {
    return Container(
      padding: EdgeInsets.fromLTRB(T.s500, T.s300, T.s500, T.s300 + MediaQuery.of(context).padding.bottom),
      decoration: const BoxDecoration(color: T.bgSecondary, border: Border(top: BorderSide(color: T.borderSubtle))),
      child: child,
    );
  }
}

/// Forest header band with rounded bottom (profile, slot picker).
class ForestHeader extends StatelessWidget {
  const ForestHeader({super.key, required this.child});
  final Widget child;
  @override
  Widget build(BuildContext context) {
    return Container(
      width: double.infinity,
      decoration: const BoxDecoration(
        gradient: T.focusGradient,
        borderRadius: BorderRadius.only(bottomLeft: Radius.circular(32), bottomRight: Radius.circular(32)),
      ),
      child: SafeArea(bottom: false, child: child),
    );
  }
}

class DemoBadge extends StatelessWidget {
  const DemoBadge({super.key});
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.only(bottom: T.s200),
      child: Align(
        alignment: AlignmentDirectional.centerStart,
        child: Container(
          padding: const EdgeInsets.symmetric(horizontal: T.s200, vertical: 3),
          decoration: BoxDecoration(color: T.warningBg, borderRadius: BorderRadius.circular(T.rS)),
          child: Text(context.t('بيانات تجريبية', 'Demo data'), style: AppText.labelS(ar, T.warning).copyWith(fontWeight: FontWeight.w700)),
        ),
      ),
    );
  }
}

class EmptyState extends StatelessWidget {
  const EmptyState({super.key, required this.icon, required this.title, this.body, this.actions = const []});
  final IconData icon;
  final String title;
  final String? body;
  final List<Widget> actions;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.all(T.s600),
      child: Column(mainAxisSize: MainAxisSize.min, children: [
        Container(
          width: 72,
          height: 72,
          decoration: BoxDecoration(color: T.surface, shape: BoxShape.circle, border: Border.all(color: T.borderSubtle)),
          child: Icon(icon, size: 30, color: T.forest700),
        ),
        const SizedBox(height: T.s400),
        Text(title, textAlign: TextAlign.center, style: AppText.titleSection(ar)),
        if (body != null) ...[const SizedBox(height: T.s200), Text(body!, textAlign: TextAlign.center, style: AppText.bodyS(ar))],
        if (actions.isNotEmpty) ...[const SizedBox(height: T.s400), Wrap(spacing: T.s200, runSpacing: T.s200, alignment: WrapAlignment.center, children: actions)],
      ]),
    );
  }
}

class ErrorView extends StatelessWidget {
  const ErrorView({super.key, required this.error, required this.onRetry});
  final ApiException? error;
  final VoidCallback onRetry;
  @override
  Widget build(BuildContext context) {
    final net = error?.isNetwork ?? false;
    return EmptyState(
      icon: net ? Icons.wifi_off_rounded : Icons.error_outline,
      title: net ? context.t('تعذّر الاتصال', "Can't connect") : context.t('حدث خطأ ما', 'Something went wrong'),
      body: net ? context.t('تحقق من اتصالك ثم حاول مرة أخرى.', 'Check your connection and try again.') : (error?.requestId != null ? '${context.t('رقم الطلب', 'Request ID')}: ${error!.requestId}' : null),
      actions: [SizedBox(width: 180, child: AppButton(kind: AppButtonKind.secondary, label: context.t('حاول مرة أخرى', 'Try again'), onPressed: onRetry))],
    );
  }
}

class Skeleton extends StatelessWidget {
  const Skeleton({super.key, this.height = 16, this.width, this.radius = T.rS});
  final double height;
  final double? width;
  final double radius;
  @override
  Widget build(BuildContext context) => Container(
        height: height,
        width: width,
        decoration: BoxDecoration(color: T.lime200.withValues(alpha: .7), borderRadius: BorderRadius.circular(radius)),
      );
}

class SkeletonList extends StatelessWidget {
  const SkeletonList({super.key, this.count = 3});
  final int count;
  @override
  Widget build(BuildContext context) => Column(children: [
        for (var i = 0; i < count; i++)
          Padding(
            padding: const EdgeInsets.only(bottom: T.s300),
            child: AppCard(
              child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: const [
                Skeleton(width: 140),
                SizedBox(height: T.s200),
                Skeleton(),
                SizedBox(height: T.s200),
                Skeleton(width: 200),
              ]),
            ),
          ),
      ]);
}

/// Renders a [Load] with skeleton / error / content. Adds the demo label.
class LoadView<D> extends StatelessWidget {
  const LoadView({super.key, required this.load, required this.onRetry, required this.builder, this.skeleton});
  final Load<D> load;
  final VoidCallback onRetry;
  final Widget Function(BuildContext, D data) builder;
  final Widget? skeleton;
  @override
  Widget build(BuildContext context) {
    if (load.isLoading) return skeleton ?? const SkeletonList();
    if (load.isError) return ErrorView(error: load.error, onRetry: onRetry);
    return Column(crossAxisAlignment: CrossAxisAlignment.stretch, children: [
      if (load.demo) const DemoBadge(),
      builder(context, load.data as D),
    ]);
  }
}

class AppSwitch extends StatelessWidget {
  const AppSwitch({super.key, required this.value, required this.onChanged});
  final bool value;
  final ValueChanged<bool>? onChanged;
  @override
  Widget build(BuildContext context) => Switch(
        value: value,
        onChanged: onChanged,
        activeThumbColor: Colors.white,
        activeTrackColor: T.forest700,
        inactiveThumbColor: T.lime500,
        inactiveTrackColor: T.lime150,
        trackOutlineColor: WidgetStateProperty.all(T.borderInput),
      );
}

/// Bottom sheet frame: handle, close button, title.
Future<R?> showAppSheet<R>(BuildContext context, {required String title, required Widget Function(BuildContext) builder}) {
  return showModalBottomSheet<R>(
    context: context,
    isScrollControlled: true,
    backgroundColor: T.bgSecondary,
    shape: const RoundedRectangleBorder(borderRadius: BorderRadius.vertical(top: Radius.circular(28))),
    builder: (c) {
      final ar = c.isAr;
      return Padding(
        padding: EdgeInsets.fromLTRB(T.s500, T.s200, T.s500, T.s500 + MediaQuery.of(c).viewInsets.bottom),
        child: SingleChildScrollView(
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Center(child: Container(width: 40, height: 4, margin: const EdgeInsets.only(bottom: T.s300), decoration: BoxDecoration(color: T.lime300, borderRadius: BorderRadius.circular(2)))),
            Row(children: [
              RoundIconButton(Icons.close, label: c.t('إغلاق', 'Close'), onTap: () => Navigator.pop(c)),
              const SizedBox(width: T.s300),
              Expanded(child: Text(title, style: AppText.titleSection(ar))),
            ]),
            const SizedBox(height: T.s400),
            builder(c),
          ]),
        ),
      );
    },
  );
}

/// Confirmation dialog in the design's style. Returns true on confirm.
Future<bool> confirmDialog(BuildContext context, {required String title, required String body, required String confirm, required String cancel, bool destructive = true}) async {
  final r = await showDialog<bool>(
    context: context,
    builder: (c) {
      final ar = c.isAr;
      return Dialog(
        backgroundColor: T.surface,
        shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rXl)),
        insetPadding: const EdgeInsets.all(T.s500),
        child: Padding(
          padding: const EdgeInsets.all(T.s500),
          child: Column(mainAxisSize: MainAxisSize.min, crossAxisAlignment: CrossAxisAlignment.stretch, children: [
            Text(title, style: AppText.titleSection(ar)),
            const SizedBox(height: T.s200),
            Text(body, style: AppText.bodyS(ar)),
            const SizedBox(height: T.s500),
            AppButton(kind: destructive ? AppButtonKind.destructive : AppButtonKind.primary, label: confirm, onPressed: () => Navigator.pop(c, true)),
            const SizedBox(height: T.s200),
            AppButton(kind: AppButtonKind.secondary, label: cancel, onPressed: () => Navigator.pop(c, false)),
          ]),
        ),
      );
    },
  );
  return r == true;
}

/// Avatar with initials (doctor).
class Avatar extends StatelessWidget {
  const Avatar(this.initials, {super.key, this.size = 52, this.onDark = false});
  final String initials;
  final double size;
  final bool onDark;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Container(
      width: size,
      height: size,
      alignment: Alignment.center,
      decoration: BoxDecoration(color: onDark ? T.forest100 : T.forest100, borderRadius: BorderRadius.circular(size * .3)),
      child: Text(initials, style: AppText.heading(ar, T.forest800)),
    );
  }
}

/// Scrollable list screen body helper with tab-safe bottom padding.
EdgeInsets get screenPad => const EdgeInsets.fromLTRB(T.s500, 0, T.s500, T.s600);

// ---------------------------------------------------------------- staff desks

enum MiniButtonKind { secondary, primary, destructive, ghost }

/// Small row action (36 high). The full-width [AppButton] is for screen-level
/// actions; this is the desk's per-row button.
class MiniButton extends StatelessWidget {
  const MiniButton(
    this.label, {
    super.key,
    this.onTap,
    this.icon,
    this.kind = MiniButtonKind.secondary,
  });

  final String label;
  final VoidCallback? onTap;
  final IconData? icon;
  final MiniButtonKind kind;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    late final Color fg, bg, border;
    switch (kind) {
      case MiniButtonKind.primary:
        fg = Colors.white;
        bg = T.actionPrimary;
        border = T.actionPrimary;
      case MiniButtonKind.destructive:
        fg = T.destructive;
        bg = Colors.transparent;
        border = T.destructive;
      case MiniButtonKind.ghost:
        fg = T.forest700;
        bg = Colors.transparent;
        border = Colors.transparent;
      case MiniButtonKind.secondary:
        fg = T.forest700;
        bg = T.surface;
        border = T.borderDefault;
    }
    final enabled = onTap != null;
    return Semantics(
      button: true,
      enabled: enabled,
      label: label,
      child: InkWell(
        borderRadius: BorderRadius.circular(T.rS),
        onTap: onTap,
        child: Container(
          height: 34,
          padding: const EdgeInsets.symmetric(horizontal: T.s300),
          decoration: BoxDecoration(
            color: enabled ? bg : T.lime150,
            borderRadius: BorderRadius.circular(T.rS),
            border: Border.all(color: enabled ? border : T.borderSubtle),
          ),
          child: Row(mainAxisSize: MainAxisSize.min, children: [
            if (icon != null) ...[
              Icon(icon, size: 15, color: enabled ? fg : T.textDisabled),
              const SizedBox(width: 5),
            ],
            Text(label,
                style: AppText.labelS(ar, enabled ? fg : T.textDisabled)
                    .copyWith(fontWeight: FontWeight.w600)),
          ]),
        ),
      ),
    );
  }
}

/// Desk counter: a label and a figure, tappable as a filter.
class StatTile extends StatelessWidget {
  const StatTile({
    super.key,
    required this.label,
    required this.count,
    this.onTap,
    this.selected = false,
    this.due = false,
    this.width = 138,
  });

  final String label;
  final int count;
  final VoidCallback? onTap;
  final bool selected;

  /// Marks a figure that needs attention (open requests, waiting arrivals).
  final bool due;
  final double width;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Semantics(
      button: onTap != null,
      selected: selected,
      child: InkWell(
        borderRadius: BorderRadius.circular(T.rL),
        onTap: onTap,
        child: Container(
          width: width,
          padding: const EdgeInsets.all(T.s300),
          decoration: BoxDecoration(
            color: selected ? T.forest50 : T.surface,
            borderRadius: BorderRadius.circular(T.rL),
            border: Border.all(
                color: selected ? T.forest700 : T.borderSubtle,
                width: selected ? 1.5 : 1),
          ),
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Text(label,
                style: AppText.helper(ar),
                maxLines: 2,
                overflow: TextOverflow.ellipsis),
            const SizedBox(height: T.s200),
            Row(children: [
              Text('$count', style: AppText.value(due ? T.terra700 : T.textPrimary).copyWith(fontSize: 24)),
              if (due) ...[
                const SizedBox(width: 6),
                Container(
                    width: 7,
                    height: 7,
                    decoration: const BoxDecoration(
                        color: T.terra500, shape: BoxShape.circle)),
              ],
            ]),
          ]),
        ),
      ),
    );
  }
}

/// The "what this screen cannot do yet" note the staff screens carry.
class NoteCard extends StatelessWidget {
  const NoteCard({
    super.key,
    required this.title,
    required this.body,
    this.icon = Icons.info_outline,
    this.tag,
  });

  final String title;
  final String body;
  final IconData icon;
  final String? tag;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Container(
      padding: const EdgeInsets.all(T.s400),
      decoration: BoxDecoration(
        color: T.surface,
        borderRadius: BorderRadius.circular(T.rL),
        border: Border.all(color: T.borderSubtle),
      ),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        Icon(icon, size: 20, color: T.textTertiary),
        const SizedBox(width: T.s300),
        Expanded(
          child: Column(crossAxisAlignment: CrossAxisAlignment.start, children: [
            Row(children: [
              Expanded(child: Text(title, style: AppText.labelM(ar))),
              if (tag != null)
                Container(
                  padding: const EdgeInsets.symmetric(horizontal: 6, vertical: 2),
                  decoration: BoxDecoration(
                      color: T.lime150,
                      borderRadius: BorderRadius.circular(4)),
                  child: Text(tag!,
                      style: AppText.labelS(ar, T.textSecondary)
                          .copyWith(fontSize: 10)),
                ),
            ]),
            const SizedBox(height: 4),
            Text(body, style: AppText.helper(ar)),
          ]),
        ),
      ]),
    );
  }
}

/// Label on the start side, value filling the rest. Used inside the staff
/// sheets and detail cards.
class KvBlock extends StatelessWidget {
  const KvBlock(this.label, this.value, {super.key, this.mono = false});
  final String label;
  final String value;
  final bool mono;
  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    return Padding(
      padding: const EdgeInsets.symmetric(vertical: 6),
      child: Row(crossAxisAlignment: CrossAxisAlignment.start, children: [
        SizedBox(width: 116, child: Text(label, style: AppText.helper(ar))),
        const SizedBox(width: T.s200),
        Expanded(
          child: Text(
            value,
            textAlign: TextAlign.start,
            style: mono
                ? AppText.value().copyWith(fontSize: 13)
                : AppText.bodyS(ar, T.textPrimary),
          ),
        ),
      ]),
    );
  }
}
