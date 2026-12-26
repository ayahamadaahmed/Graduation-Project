/// Validators return an l10n KEY (or null). Screens translate with context.tr.
class Validators {
  static final _digits14 = RegExp(r'^\d{14}$');

  /// Arabic-Indic digits -> Western, spaces trimmed.
  static String normalizeDigits(String s) {
    const ar = '٠١٢٣٤٥٦٧٨٩';
    final b = StringBuffer();
    for (final c in s.trim().split('')) {
      final i = ar.indexOf(c);
      b.write(i >= 0 ? '$i' : c);
    }
    return b.toString();
  }

  static String? nationalId(String? v) =>
      _digits14.hasMatch(normalizeDigits(v ?? '')) ? null : 'err.nid';

  static String? required(String? v) =>
      (v == null || v.isEmpty) ? 'err.required' : null;

  static String? phone(String? v) {
    final d = normalizeDigits(v ?? '').replaceAll(RegExp(r'[\s\-+]'), '');
    return RegExp(r'^\d{6,30}$').hasMatch(d) ? null : 'err.phone';
  }

  /// Backend: password 10..256 chars.
  static String? newPassword(String? v) =>
      (v != null && v.length >= 10 && v.length <= 256) ? null : 'err.pw.short';

  static String? code(String? v) =>
      RegExp(r'^\d{6}$').hasMatch(normalizeDigits(v ?? '')) ? null : 'err.code';
}
