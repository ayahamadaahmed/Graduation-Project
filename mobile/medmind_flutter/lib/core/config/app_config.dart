import 'package:flutter/foundation.dart';

/// The ONE place to change the backend address.
///
/// Option 1 (no code change): pass it at run time
///   flutter run --dart-define=API_BASE_URL=http://192.168.1.20:8000
/// Option 2: edit [_localDefault] / [_androidEmulatorDefault] below.
/// When the real backend URL arrives, set [_productionUrl] or use option 1.
class AppConfig {
  AppConfig._();

  static const String _fromEnv = String.fromEnvironment('API_BASE_URL');

  static const String _localDefault = 'http://127.0.0.1:8000';
  static const String _androidEmulatorDefault = 'http://10.0.2.2:8000';

  // TODO: fill in when the backend team provides the real URL.
  static const String _productionUrl = '';

  static String get baseUrl {
    if (_fromEnv.isNotEmpty) return _fromEnv;
    if (_productionUrl.isNotEmpty) return _productionUrl;
    if (!kIsWeb && defaultTargetPlatform == TargetPlatform.android) {
      return _androidEmulatorDefault;
    }
    return _localDefault;
  }

  /// Tenant key (X-Tenant-ID). Not needed by patient auth routes, only by
  /// tenant routes such as /api/v1/slots. Supplied by the backend team.
  static const String tenantKey = String.fromEnvironment('TENANT_KEY');

  /// Demo data for screens whose backend endpoint does not exist yet
  /// (appointments, booking, departments, lab tests, doctor bio) and as a
  /// fallback when a real endpoint returns nothing. Every demo-backed
  /// screen shows a "Demo data" label. Turn off for production:
  ///   flutter run --dart-define=DEMO_DATA=false
  static const bool useDemoData =
      bool.fromEnvironment('DEMO_DATA', defaultValue: true);

  /// PREVIEW BUILDS ONLY, off by default:
  ///   flutter build web --dart-define=DEMO_LOGIN=true
  ///
  /// When it is on, the patient sign-in accepts any national ID and any
  /// password, and the staff sign-in accepts any credentials plus an explicit
  /// role picker, so all four portals can be opened with no backend running.
  /// Nothing behind it talks to the network: the demo session is built in the
  /// auth repositories, every screen then shows the app's own labelled demo
  /// data ("بيانات تجريبية"), and [DemoRibbon] puts a strip above every screen.
  /// With the flag off this is a compile-time false and the app behaves
  /// exactly as it did before.
  static const bool demoLogin = bool.fromEnvironment('DEMO_LOGIN');

  /// Token refresh routes: one per session kind. Kept here so the two
  /// backends routes are visible in the same place as the base URL.
  static const String patientRefreshPath = '/api/v1/patient-auth/refresh';
  static const String staffRefreshPath = '/api/v1/auth/refresh';

  // ---- AI services (chat assistant, clinical notes) ------------------------
  // The AI developer's service. Empty means "not configured": the assistant
  // and the AI note review then show an honest "not available yet" state.
  //   flutter run --dart-define=AGENT_BASE_URL=https://...
  static const String agentBaseUrl = String.fromEnvironment('AGENT_BASE_URL');

  /// Only a fallback: the LiveKit URL normally comes from our backend in the
  /// token response. Never put an API secret here, only the public wss URL.
  static const String livekitUrlFallback = String.fromEnvironment('LIVEKIT_URL');

  static bool get assistantEnabled => agentBaseUrl.isNotEmpty;

  /// The room still needs a token from our backend, so this only says the
  /// feature exists in this build.
  static bool get teleconsultEnabled => true;

  static const Duration connectTimeout = Duration(seconds: 15);
  static const Duration receiveTimeout = Duration(seconds: 30);
}
