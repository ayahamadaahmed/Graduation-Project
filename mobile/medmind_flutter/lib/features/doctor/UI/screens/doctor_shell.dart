import 'package:flutter/material.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import 'doctor_profile_screen.dart';
import 'inbox_screen.dart';
import 'patient_lookup_screen.dart';
import 'schedule_screen.dart';
import 'today_screen.dart';

/// The doctor app after sign-in: five tabs, one navigator per tab, same
/// behaviour as the patient shell (back returns to the tab root).
class DoctorShell extends StatefulWidget {
  const DoctorShell({super.key});
  @override
  State<DoctorShell> createState() => _DoctorShellState();
}

class _DoctorShellState extends State<DoctorShell> {
  final _keys = List.generate(5, (_) => GlobalKey<NavigatorState>());
  int _index = 0;

  static const _roots = <Widget>[
    TodayScreen(),
    PatientLookupScreen(),
    ScheduleScreen(),
    InboxScreen(),
    DoctorProfileScreen(),
  ];

  void _go(int i, {bool toRoot = true}) {
    if (toRoot) _keys[i].currentState?.popUntil((r) => r.isFirst);
    setState(() => _index = i);
  }

  void _handleBack() {
    final nav = _keys[_index].currentState;
    if (nav != null && nav.canPop()) {
      nav.popUntil((r) => r.isFirst);
      return;
    }
    if (_index != 0) {
      setState(() => _index = 0);
      return;
    }
    Navigator.of(context).maybePop();
  }

  @override
  Widget build(BuildContext context) {
    final ar = context.isAr;
    final items = [
      (Icons.today_outlined, Icons.today, context.t('اليوم', 'Today')),
      (Icons.people_outline, Icons.people, context.t('المرضى', 'Patients')),
      (Icons.event_available_outlined, Icons.event_available, context.t('جدولي', 'Schedule')),
      (Icons.inbox_outlined, Icons.inbox, context.t('الوارد', 'Inbox')),
      (Icons.person_outline, Icons.person, context.t('حسابي', 'Profile')),
    ];
    return PopScope(
      canPop: false,
      onPopInvokedWithResult: (didPop, _) {
        if (!didPop) _handleBack();
      },
      child: Scaffold(
        backgroundColor: T.bgPrimary,
        body: IndexedStack(
          index: _index,
          children: [
            for (var i = 0; i < 5; i++)
              Navigator(
                key: _keys[i],
                onGenerateRoute: (_) =>
                    MaterialPageRoute(builder: (_) => _roots[i]),
              ),
          ],
        ),
        bottomNavigationBar: Container(
          decoration: const BoxDecoration(
              color: T.bgSecondary,
              border: Border(top: BorderSide(color: T.borderSubtle))),
          padding: EdgeInsets.only(bottom: MediaQuery.of(context).padding.bottom),
          child: SizedBox(
            height: 64,
            child: Row(children: [
              for (var i = 0; i < items.length; i++)
                Expanded(
                  child: Semantics(
                    button: true,
                    selected: i == _index,
                    label: items[i].$3,
                    child: InkWell(
                      onTap: () => _go(i),
                      child: Column(mainAxisAlignment: MainAxisAlignment.center, children: [
                        Icon(i == _index ? items[i].$2 : items[i].$1,
                            size: 24,
                            color: i == _index ? T.forest700 : T.textTertiary),
                        const SizedBox(height: 2),
                        Text(items[i].$3,
                            maxLines: 1,
                            overflow: TextOverflow.ellipsis,
                            style: AppText.labelS(ar,
                                    i == _index ? T.forest700 : T.textTertiary)
                                .copyWith(
                                    fontWeight: i == _index
                                        ? FontWeight.w700
                                        : FontWeight.w500,
                                    fontSize: 11)),
                        const SizedBox(height: 3),
                        AnimatedContainer(
                          duration: T.dQuick,
                          width: i == _index ? 16 : 0,
                          height: 3,
                          decoration: BoxDecoration(
                              color: T.terra500,
                              borderRadius: BorderRadius.circular(2)),
                        ),
                      ]),
                    ),
                  ),
                ),
            ]),
          ),
        ),
      ),
    );
  }
}
