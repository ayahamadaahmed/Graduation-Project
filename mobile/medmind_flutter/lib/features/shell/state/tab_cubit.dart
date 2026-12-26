import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

/// Bottom-tab selection plus one Navigator per tab, so detail screens keep
/// the tab bar. Tabs: 0 home, 1 find care, 2 appointments, 3 ask (assistant),
/// 4 records, 5 account.
class TabCubit extends Cubit<int> {
  TabCubit() : super(0);

  final navKeys = List.generate(6, (_) => GlobalKey<NavigatorState>());

  void go(int i, {bool toRoot = true}) {
    if (toRoot) navKeys[i].currentState?.popUntil((r) => r.isFirst);
    emit(i);
  }

  /// Switches tab and pushes [page] inside it.
  void open(int i, Widget page) {
    emit(i);
    navKeys[i].currentState?.popUntil((r) => r.isFirst);
    navKeys[i].currentState?.push(MaterialPageRoute(builder: (_) => page));
  }

  /// Back handling: inside a tab it returns straight to that tab's root
  /// (no page-by-page unwinding), else it returns to Home, else false.
  bool handleBack() {
    final nav = navKeys[state].currentState;
    if (nav != null && nav.canPop()) {
      nav.popUntil((r) => r.isFirst);
      return true;
    }
    if (state != 0) {
      emit(0);
      return true;
    }
    return false;
  }
}
