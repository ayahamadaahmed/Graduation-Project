import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../../account/UI/screens/account_screen.dart';
import '../../../booking/UI/screens/my_appointments_screen.dart';
import '../../../discovery/UI/screens/find_care_screen.dart';
import '../../../assistant/UI/screens/assistant_screen.dart';
import '../../../home/UI/screens/home_screen.dart';
import '../../../records/UI/screens/records_screen.dart';
import '../../state/tab_cubit.dart';

/// Signed-in shell: five tabs, each with its own navigator and the
/// bottom bar from the design.
class MainShell extends StatelessWidget {
  const MainShell({super.key});

  @override
  Widget build(BuildContext context) {
    final tabs = context.read<TabCubit>();
    final roots = <Widget Function()>[
      () => const HomeScreen(),
      () => const FindCareScreen(),
      () => const MyAppointmentsScreen(),
      () => const AssistantScreen(),
      () => const RecordsScreen(),
      () => const AccountScreen(),
    ];
    return BlocBuilder<TabCubit, int>(
      builder: (context, index) => PopScope(
        canPop: false,
        onPopInvokedWithResult: (didPop, _) {
          if (didPop) return;
          if (!tabs.handleBack()) Navigator.of(context).maybePop();
        },
        child: Scaffold(
          backgroundColor: T.bgPrimary,
          body: IndexedStack(index: index, children: [
            for (var i = 0; i < 6; i++)
              Navigator(
                key: tabs.navKeys[i],
                onGenerateRoute: (_) => MaterialPageRoute(builder: (_) => roots[i]()),
              ),
          ]),
          bottomNavigationBar: _TabBar(index: index, onTap: (i) => i == index ? tabs.go(i) : tabs.go(i, toRoot: false)),
        ),
      ),
    );
  }
}

class _TabBar extends StatelessWidget {
  const _TabBar({required this.index, required this.onTap});
  final int index;
  final ValueChanged<int> onTap;

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final items = [
      (Icons.home_outlined, Icons.home_rounded, context.t('الرئيسية', 'Home')),
      (Icons.search, Icons.search, context.t('ابحث', 'Find care')),
      (Icons.calendar_today_outlined, Icons.calendar_today, context.t('مواعيدي', 'Appointments')),
      (Icons.chat_bubble_outline, Icons.chat_bubble, context.t('اسأل', 'Ask')),
      (Icons.description_outlined, Icons.description, context.t('سجلاتي', 'Records')),
      (Icons.person_outline, Icons.person, context.t('حسابي', 'Account')),
    ];
    return Container(
      decoration: const BoxDecoration(color: T.bgSecondary, border: Border(top: BorderSide(color: T.borderSubtle))),
      padding: EdgeInsets.only(bottom: MediaQuery.of(context).padding.bottom),
      child: SizedBox(
        height: 64,
        child: Row(children: [
          for (var i = 0; i < items.length; i++)
            Expanded(
              child: Semantics(
                button: true,
                selected: i == index,
                label: items[i].$3,
                child: InkWell(
                  onTap: () => onTap(i),
                  child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                    Icon(i == index ? items[i].$2 : items[i].$1, size: 24, color: i == index ? T.forest700 : T.textTertiary),
                    const SizedBox(height: 2),
                    Text(items[i].$3, maxLines: 1, overflow: TextOverflow.ellipsis, style: AppText.labelS(ar, i == index ? T.forest700 : T.textTertiary).copyWith(fontWeight: i == index ? FontWeight.w700 : FontWeight.w500, fontSize: 11)),
                    const SizedBox(height: 3),
                    AnimatedContainer(duration: T.dQuick, width: i == index ? 16 : 0, height: 3, decoration: BoxDecoration(color: T.terra500, borderRadius: BorderRadius.circular(2))),
                  ]),
                ),
              ),
            ),
        ]),
      ),
    );
  }
}
