import 'package:flutter/material.dart';
import 'package:flutter_bloc/flutter_bloc.dart';
import 'package:shared_preferences/shared_preferences.dart';

class AppSettings {
  const AppSettings({required this.locale, required this.onboardingDone, this.textScale = 1.0});
  final Locale locale;
  final bool onboardingDone;
  final double textScale;
  AppSettings copyWith({Locale? locale, bool? onboardingDone, double? textScale}) => AppSettings(
      locale: locale ?? this.locale, onboardingDone: onboardingDone ?? this.onboardingDone, textScale: textScale ?? this.textScale);
}

/// Language, text size and first-run flag, persisted on the device.
class AppSettingsCubit extends Cubit<AppSettings> {
  AppSettingsCubit(this._prefs)
      : super(AppSettings(
          locale: Locale(_prefs.getString(_kLang) ?? 'ar'),
          onboardingDone: _prefs.getBool(_kDone) ?? false,
          textScale: _prefs.getDouble(_kScale) ?? 1.0,
        ));

  final SharedPreferences _prefs;
  static const _kLang = 'lang';
  static const _kDone = 'onboarding_done';
  static const _kScale = 'text_scale';

  Future<void> setLanguage(String code) async {
    await _prefs.setString(_kLang, code);
    emit(state.copyWith(locale: Locale(code)));
  }

  Future<void> setTextScale(double v) async {
    await _prefs.setDouble(_kScale, v);
    emit(state.copyWith(textScale: v));
  }

  Future<void> completeOnboarding() async {
    await _prefs.setBool(_kDone, true);
    emit(state.copyWith(onboardingDone: true));
  }
}
