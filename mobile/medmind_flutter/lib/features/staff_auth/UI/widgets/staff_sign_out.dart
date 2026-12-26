import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';

import '../../../../core/l10n/l10n.dart';
import '../../state/staff_auth_bloc.dart';
import '../../state/staff_auth_event.dart';

/// Sign out from any staff portal. The shell owns the app-level action, so the
/// gate can switch back to the welcome screen.
Future<void> confirmStaffSignOut(BuildContext context) async {
  final ok = await showDialog<bool>(
    context: context,
    builder: (c) => AlertDialog(
      title: Text(c.t('تسجيل الخروج؟', 'Sign out?')),
      content: Text(c.t('ستحتاج كود المؤسسة وبريدك وكلمة المرور للدخول مرة أخرى.',
          'You will need your organisation code, e-mail and password to sign in again.')),
      actions: [
        TextButton(
            onPressed: () => Navigator.pop(c, false),
            child: Text(c.t('إلغاء', 'Cancel'))),
        TextButton(
            onPressed: () => Navigator.pop(c, true),
            child: Text(c.t('تسجيل الخروج', 'Sign out'))),
      ],
    ),
  );
  if (ok == true && context.mounted) {
    context.read<StaffAuthBloc>().add(const StaffLogoutRequested());
  }
}
