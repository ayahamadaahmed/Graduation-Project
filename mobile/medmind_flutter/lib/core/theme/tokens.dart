import 'package:flutter/material.dart';

/// Values copied from tokens.json (Living Light design system).
class T {
  T._();
  // Limestone
  static const lime0 = Color(0xFFFFFEFB);
  static const lime50 = Color(0xFFFBF8F3);
  static const lime100 = Color(0xFFF5F1EA);
  static const lime150 = Color(0xFFEFE9E0);
  static const lime200 = Color(0xFFE6DFD4);
  static const lime300 = Color(0xFFD6CDBF);
  static const lime400 = Color(0xFFADA598);
  static const lime500 = Color(0xFF827C72);
  static const lime600 = Color(0xFF635F59);
  static const lime700 = Color(0xFF48504B);
  static const lime800 = Color(0xFF2D3532);
  static const lime900 = Color(0xFF18201D);
  // Forest
  static const forest50 = Color(0xFFEEF5F1);
  static const forest100 = Color(0xFFDCEBE4);
  static const forest200 = Color(0xFFB8D5C9);
  static const forest300 = Color(0xFF8DB9A8);
  static const forest400 = Color(0xFF5F9885);
  static const forest500 = Color(0xFF3D7A67);
  static const forest600 = Color(0xFF2B6151);
  static const forest700 = Color(0xFF1F4D42);
  static const forest800 = Color(0xFF183D35);
  static const forest900 = Color(0xFF112D27);
  static const forest950 = Color(0xFF0B1F1B);
  // Terracotta
  static const terra50 = Color(0xFFFCF1EA);
  static const terra300 = Color(0xFFE4A27F);
  static const terra500 = Color(0xFFBC5F35);
  static const terra600 = Color(0xFFA24C26);
  static const terra700 = Color(0xFF853D1F);

  // Semantic
  static const bgPrimary = lime100;
  static const bgSecondary = lime50;
  static const surface = lime0;
  static const sunken = lime150;
  static const textPrimary = lime900;
  static const textSecondary = lime700;
  static const textTertiary = lime600;
  static const textDisabled = lime500;
  static const textOnFocusPrimary = Color(0xFFF4F0E8);
  static const textOnFocusSecondary = Color(0xFFBCCDC6);
  static const borderSubtle = lime200;
  static const borderInput = lime500;
  static const borderDefault = lime300;
  static const actionPrimary = forest700;
  static const actionPrimaryHover = forest800;
  static const actionPrimaryPressed = forest900;
  static const actionPrimaryDisabled = lime200;
  static const actionAccent = terra600;
  static const destructive = Color(0xFFA3213F);
  static const focusRing = forest500;

  static const success = Color(0xFF3C6B1F);
  static const successBg = Color(0xFFE8F0DC);
  static const warning = Color(0xFF8A5A00);
  static const warningBg = Color(0xFFFBF0D6);
  static const error = Color(0xFFA3213F);
  static const errorBg = Color(0xFFF8E3E8);
  static const info = Color(0xFF2D5A86);
  static const infoBg = Color(0xFFE3ECF5);

  // Space (4-pt)
  static const s100 = 4.0;
  static const s200 = 8.0;
  static const s300 = 12.0;
  static const s400 = 16.0;
  static const s500 = 20.0;
  static const s600 = 24.0;
  static const s800 = 32.0;
  static const s1000 = 40.0;
  static const s1200 = 48.0;

  // Radius
  static const rS = 8.0;
  static const rM = 12.0;
  static const rL = 16.0;
  static const rXl = 24.0;

  // Motion
  static const dFast = Duration(milliseconds: 100);
  static const dQuick = Duration(milliseconds: 160);
  static const dBase = Duration(milliseconds: 240);
  static const dSlow = Duration(milliseconds: 320);
  static const easeStandard = Cubic(.2, 0, 0, 1);

  // Elevation
  static final elevation1 = [
    BoxShadow(
        color: lime900.withValues(alpha: .06),
        blurRadius: 2,
        offset: const Offset(0, 1)),
  ];
  static final elevation2 = [
    BoxShadow(
        color: lime900.withValues(alpha: .06),
        blurRadius: 2,
        offset: const Offset(0, 1)),
    BoxShadow(
        color: lime900.withValues(alpha: .20),
        blurRadius: 24,
        spreadRadius: -14,
        offset: const Offset(0, 10)),
  ];

  /// light.focus : forest panel with warm and cool glows.
  static const focusGradient = LinearGradient(
    begin: Alignment.topCenter,
    end: Alignment.bottomCenter,
    colors: [Color(0xFF163A31), Color(0xFF0F2A24)],
  );
}
