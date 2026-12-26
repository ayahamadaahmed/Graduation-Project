import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/state/load_cubit.dart';
import '../../../../core/theme/app_theme.dart';
import '../../../../core/theme/tokens.dart';
import '../../data/lab_models.dart';
import '../../data/lab_repository.dart';
import 'lab_bookings_screen.dart';
import 'lab_home_screen.dart';
import 'lab_profile_screen.dart';
import 'lab_queue_screen.dart';

/// The laboratory app after sign-in: four tabs, one navigator per tab, the
/// same behaviour as the doctor and front-desk shells.
class LabShell extends StatefulWidget {
  const LabShell({super.key});
  @override
  State<LabShell> createState() => _LabShellState();
}

class _LabShellState extends State<LabShell> {
  final _keys = List.generate(4, (_) => GlobalKey<NavigatorState>());
  int _index = 0;

  static const _roots = <Widget>[
    LabHomeScreen(),
    LabBookingsScreen(),
    LabQueueScreen(),
    LabProfileScreen(),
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
      (Icons.science_outlined, Icons.science, context.t('المختبر', 'Lab')),
      (Icons.event_note_outlined, Icons.event_note, context.t('الحجوزات', 'Bookings')),
      (Icons.fact_check_outlined, Icons.fact_check, context.t('النتائج', 'Results')),
      (Icons.person_outline, Icons.person, context.t('حسابي', 'Profile')),
    ];
    return BlocProvider<LoadCubit<LabSnapshot>>(
      create: (c) {
        final repo = c.read<LabRepository>();
        return LoadCubit<LabSnapshot>(() async => repo.snapshot());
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
