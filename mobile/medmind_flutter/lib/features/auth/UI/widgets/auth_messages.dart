import 'package:flutter/widgets.dart';

import '../../../../core/l10n/l10n.dart';
import '../../../../core/network/api_exception.dart';

/// Backend error -> localized text. Branch on `detail.code`, never on text.
String authErrorText(BuildContext c, ApiException e) {
  switch (e.code) {
    case 'NETWORK':
      return c.tr('err.network');
    case 'TIMEOUT':
      return c.tr('err.timeout');
    case 'INVALID_CREDENTIALS':
      return c.tr('err.invalid.field');
    case 'CODE_INVALID':
      return c.tr('err.code.invalid');
    case 'INTERNAL_ERROR':
      return c.tr('err.generic');
    default:
      return e.message.isEmpty ? c.tr('err.generic') : e.message;
  }
}

/// Little helper to translate a validator key.
String? vt(BuildContext c, String? key) => key == null ? null : c.tr(key);
