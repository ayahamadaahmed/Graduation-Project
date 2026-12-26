import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../data/reception_models.dart';
import '../../data/reception_repository.dart';
import 'desk_home_screen.dart';
import 'escalations_screen.dart';
import 'reception_profile_screen.dart';
import 'requests_screen.dart';

/// The receptionist app after sign-in: four tabs, one navigator per tab, the
/// same behaviour as the doctor shell (back returns to the tab root).
class ReceptionShell extends StatefulWidget {
  const ReceptionShell({super.key});
  @override
  State<ReceptionShell> createState() => _ReceptionShellState();
}

class _ReceptionShellState extends State<ReceptionShell> {
  final _keys = List.generate(4, (_) => GlobalKey<NavigatorState>());
  int _index = 0;

  static const _roots = <Widget>[
    DeskHomeScreen(),
    RequestsScreen(),
    EscalationsScreen(),
    ReceptionProfileScreen(),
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
      (Icons.today_outlined, Icons.today, context.t('الاستقبال', 'Front desk')),
      (Icons.list_alt_outlined, Icons.list_alt, context.t('الطلبات', 'Requests')),
      (Icons.forum_outlined, Icons.forum, context.t('التصعيدات', 'Escalations')),
      (Icons.person_outline, Icons.person, context.t('حسابي', 'Profile')),
    ];
    return BlocProvider<LoadCubit<DeskSnapshot>>(
      create: (c) {
        final repo = c.read<ReceptionRepository>();
        return LoadCubit<DeskSnapshot>(() async => repo.snapshot());
      },
      child: PopScope(
        canPop: false,
        onPopInvokedWithResult: (didPop, _) {
          if (!didPop) _handleBack();
        },
        child: Scaffold(
          backgroundColor: T.bgPrimary,
          body: IndexedStack(
            index: _index,
            children: [
              for (var i = 0; i < 4; i++)
                Navigator(
                  key: _keys[i],
                  onGenerateRoute: (_) => MaterialPageRoute(builder: (_) => _roots[i]),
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
                              size: 24, color: i == _index ? T.forest700 : T.textTertiary),
                          const SizedBox(height: 2),
                          Text(items[i].$3,
                              maxLines: 1,
                              overflow: TextOverflow.ellipsis,
                              style: AppText.labelS(ar, i == _index ? T.forest700 : T.textTertiary)
                                  .copyWith(
                                      fontWeight: i == _index ? FontWeight.w700 : FontWeight.w500,
                                      fontSize: 11)),
                          const SizedBox(height: 3),
                          AnimatedContainer(
                            duration: T.dQuick,
                            width: i == _index ? 16 : 0,
                            height: 3,
                            decoration: BoxDecoration(
                                color: T.terra500, borderRadius: BorderRadius.circular(2)),
                          ),
                        ]),
                      ),
                    ),
                  ),
              ]),
            ),
          ),
        ),
      ),
    );
  }
}
