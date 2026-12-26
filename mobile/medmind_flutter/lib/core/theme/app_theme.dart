import 'package:flutter/material.dart';
import 'package:google_fonts/google_fonts.dart';

import 'tokens.dart';

/// Text styles from the design spec. Arabic UI: Noto Sans Arabic, Latin UI:
/// IBM Plex Sans, display and titles: Alexandria, values: IBM Plex Mono.
class AppText {
  AppText._();

  static TextStyle _body(bool ar, double size, FontWeight w, double lineAr,
      double lineEn, [Color c = T.textPrimary]) {
    final base = ar ? GoogleFonts.notoSansArabic : GoogleFonts.ibmPlexSans;
    return base(
        fontSize: size,
        fontWeight: w,
        height: (ar ? lineAr : lineEn) / size,
        color: c);
  }

  static TextStyle _display(double size, double lineAr, double lineEn, bool ar,
          [Color c = T.textPrimary]) =>
      GoogleFonts.alexandria(
          fontSize: size,
          fontWeight: FontWeight.w600,
          height: (ar ? lineAr : lineEn) / size,
          color: c);

  static TextStyle displayL(bool ar, [Color c = T.textPrimary]) =>
      _display(40, 52, 48, ar, c);
  static TextStyle displayM(bool ar, [Color c = T.textPrimary]) =>
      _display(32, 44, 40, ar, c);
  static TextStyle titlePage(bool ar, [Color c = T.textPrimary]) =>
      _display(26, 38, 34, ar, c);
  static TextStyle titleSection(bool ar, [Color c = T.textPrimary]) =>
      _display(20, 30, 28, ar, c);
  static TextStyle heading(bool ar, [Color c = T.textPrimary]) =>
      _body(ar, 17, FontWeight.w600, 28, 24, c);
  static TextStyle bodyL(bool ar, [Color c = T.textPrimary]) =>
      _body(ar, 17, FontWeight.w400, 30, 26, c);
  static TextStyle bodyM(bool ar, [Color c = T.textPrimary]) =>
      _body(ar, 16, FontWeight.w400, 27, 24, c);
  static TextStyle bodyS(bool ar, [Color c = T.textSecondary]) =>
      _body(ar, 14, FontWeight.w400, 24, 20, c);
  static TextStyle labelM(bool ar, [Color c = T.textPrimary]) =>
      _body(ar, 14, FontWeight.w500, 22, 20, c);
  static TextStyle labelS(bool ar, [Color c = T.textSecondary]) =>
      _body(ar, 12, FontWeight.w500, 20, 16, c);
  static TextStyle helper(bool ar, [Color c = T.textTertiary]) =>
      _body(ar, 13, FontWeight.w400, 22, 18, c);
  static TextStyle input(bool ar) =>
      _body(ar, 16, FontWeight.w400, 26, 24, T.textPrimary);

  /// Times, IDs, money, references: IBM Plex Mono.
  static TextStyle value([Color c = T.textPrimary]) => GoogleFonts.ibmPlexMono(
      fontSize: 15, fontWeight: FontWeight.w500, height: 20 / 15, color: c);
  static TextStyle unit([Color c = T.textTertiary]) => GoogleFonts.ibmPlexMono(
      fontSize: 12, fontWeight: FontWeight.w400, height: 16 / 12, color: c);
}

ThemeData buildTheme(Locale locale) {
  final ar = locale.languageCode == 'ar';
  final scheme = ColorScheme.fromSeed(
    seedColor: T.forest700,
    primary: T.forest700,
    onPrimary: Colors.white,
    surface: T.surface,
    error: T.error,
  );
  final base = ar
      ? GoogleFonts.notoSansArabicTextTheme()
      : GoogleFonts.ibmPlexSansTextTheme();
  return ThemeData(
    useMaterial3: true,
    colorScheme: scheme,
    scaffoldBackgroundColor: T.bgPrimary,
    textTheme: base,
    splashFactory: InkRipple.splashFactory,
    snackBarTheme: SnackBarThemeData(
      behavior: SnackBarBehavior.floating,
      backgroundColor: T.forest950,
      contentTextStyle: AppText.bodyS(ar, T.textOnFocusPrimary),
      shape: RoundedRectangleBorder(borderRadius: BorderRadius.circular(T.rM)),
    ),
  );
}
