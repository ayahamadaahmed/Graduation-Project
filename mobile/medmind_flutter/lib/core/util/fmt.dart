import 'package:flutter/widgets.dart';
import 'package:flutter/services.dart';

/// Dates and money. Western numerals always; weeks start on Saturday;
/// times come from the API as Africa/Cairo wall-clock strings and are shown
/// as received (never converted or computed).
class Fmt {
  Fmt._();

  static const _wdAr = ['الإثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت', 'الأحد'];
  static const _wdEn = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'];
  static const _wdEnLong = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday'];
  static const _moAr = ['يناير', 'فبراير', 'مارس', 'أبريل', 'مايو', 'يونيو', 'يوليو', 'أغسطس', 'سبتمبر', 'أكتوبر', 'نوفمبر', 'ديسمبر'];
  static const _moEn = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  static const _moEnLong = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];

  static String weekday(DateTime d, bool ar, {bool long = false}) =>
      ar ? _wdAr[d.weekday - 1] : (long ? _wdEnLong : _wdEn)[d.weekday - 1];
  static String month(DateTime d, bool ar, {bool long = false}) =>
      ar ? _moAr[d.month - 1] : (long ? _moEnLong : _moEn)[d.month - 1];

  /// "12 Dec" / "12 ديسمبر"
  static String dayMonth(DateTime d, bool ar) => '${d.day} ${month(d, ar)}';

  /// "Sat 12 Dec"
  static String dayLong(DateTime d, bool ar) =>
      '${weekday(d, ar)} ${d.day} ${month(d, ar)}';

  static String monthYear(DateTime d, bool ar) =>
      '${month(d, ar, long: true)} ${d.year}';

  static String hm(String t) => t.length >= 5 ? t.substring(0, 5) : t;

  static DateTime? date(String? s) {
    if (s == null || s.isEmpty) return null;
    final d = DateTime.tryParse(s);
    return d == null ? null : DateTime(d.year, d.month, d.day);
  }

  static DateTime? dateTime(String? s) {
    if (s == null || s.isEmpty) return null;
    return DateTime.tryParse(s)?.toLocal();
  }

  static String iso(DateTime d) =>
      '${d.year.toString().padLeft(4, '0')}-${d.month.toString().padLeft(2, '0')}-${d.day.toString().padLeft(2, '0')}';

  static String money(Object? v, bool ar) {
    if (v == null) return '';
    final n = num.tryParse(v.toString());
    final s = n == null ? v.toString() : (n % 1 == 0 ? n.toInt().toString() : n.toStringAsFixed(2));
    return 'EGP $s';
  }

  static String minutes(int m, bool ar) => ar ? '$m دقيقة' : '$m min';

  static String initials(String name, bool ar) {
    final parts = name
        .replaceAll(RegExp(r'^(د\.|Dr\.?)\s*'), '')
        .trim()
        .split(RegExp(r'\s+'))
        .where((e) => e.isNotEmpty)
        .toList();
    if (parts.isEmpty) return '?';
    if (parts.length == 1) return parts.first.characters.first;
    return '${parts.first.characters.first} ${parts[1].characters.first}';
  }

  /// Relative "2 hours ago" style, small and local.
  static String ago(DateTime d, bool ar) {
    final diff = DateTime.now().difference(d);
    if (diff.inMinutes < 1) return ar ? 'الآن' : 'just now';
    if (diff.inMinutes < 60) return ar ? 'منذ ${diff.inMinutes} دقيقة' : '${diff.inMinutes} min ago';
    if (diff.inHours < 24) {
      final h = diff.inHours;
      if (ar) return h == 1 ? 'منذ ساعة' : (h == 2 ? 'منذ ساعتين' : 'منذ $h ساعات');
      return '$h h ago';
    }
    return dayMonth(d, ar);
  }

  static Future<void> copy(String text) => Clipboard.setData(ClipboardData(text: text));
}

