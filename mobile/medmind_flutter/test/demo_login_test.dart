import 'package:flutter_test/flutter_test.dart';
import 'package:medmind_flutter/core/config/app_config.dart';
import 'package:medmind_flutter/core/network/api_client.dart';
import 'package:medmind_flutter/core/session/session_kind.dart';
import 'package:medmind_flutter/core/storage/token_storage.dart';
import 'package:medmind_flutter/features/auth/data/auth_remote_data_source.dart';
import 'package:medmind_flutter/features/auth/data/auth_repository.dart';
import 'package:medmind_flutter/features/assistant/data/assistant_gateway.dart';
import 'package:medmind_flutter/features/assistant/data/assistant_models.dart';
import 'package:medmind_flutter/features/staff_auth/data/staff_auth_remote_data_source.dart';
import 'package:medmind_flutter/features/staff_auth/data/staff_auth_repository.dart';

/// The preview sign-in (--dart-define=DEMO_LOGIN=true) is gated by a
/// compile-time flag, so the same file covers both runs:
///   flutter test                         -> the flag is off, normal build
///   flutter test --dart-define=DEMO_LOGIN=true -> the demo path
void main() {
  late TokenStorage tokens;
  late AuthRepository patient;
  late StaffAuthRepository staff;

  setUp(() {
    tokens = TokenStorage();
    final api = ApiClient(tokens: tokens);
    patient = AuthRepository(AuthRemoteDataSource(api), tokens);
    staff = StaffAuthRepository(StaffAuthRemoteDataSource(api), tokens);
  });

  test('the demo flag is off unless it is asked for', () {
    // A normal build must never behave like the preview.
    expect(AppConfig.demoLogin, isFalse,
        reason: 'run with --dart-define=DEMO_LOGIN=true for the preview run');
  }, skip: AppConfig.demoLogin);

  test('the demo flag is on in a preview build', () {
    expect(AppConfig.demoLogin, isTrue);
  }, skip: !AppConfig.demoLogin);

  test('patient demo sign-in returns the demo patient, not a session', () async {
    if (!AppConfig.demoLogin) return;
    final p = await patient.login('29604121201234', 'anything');
    expect(p.patientId, 'demo-patient');
    expect(p.name, isNotEmpty);
    expect(p.identityState, 'identity_verified');
  });

  test('staff demo sign-in opens the portal of the picked role', () async {
    if (!AppConfig.demoLogin) return;
    for (final role in [
      StaffRole.doctor,
      StaffRole.receptionist,
      StaffRole.labStaff,
    ]) {
      final out = await staff.login(
        tenantCode: 'demo-clinic',
        email: 'demo@medmind.app',
        password: 'x',
        demoRole: role,
      );
      // No MFA detour in the preview.
      expect(out.needsMfa, isFalse);
      final profile = await staff.me();
      expect(profile.role, role);
      expect(StaffRole.canUseStaffApp(profile.role), isTrue);
    }
  });

  test('the demo profile never claims a portal it does not have', () async {
    if (!AppConfig.demoLogin) return;
    await staff.login(
        tenantCode: 't', email: 'e@x', password: 'p',
        demoRole: StaffRole.doctor);
    expect(StaffRole.portalFor((await staff.me()).role), StaffRole.doctorApp);
  });

  group('assistant', () {
    test('a normal build with no AI address keeps the unavailable gateway', () {
      if (AppConfig.demoLogin) return;
      expect(assistantGateway(), isA<UnavailableGateway>());
    });

    test('a preview build answers locally', () async {
      if (!AppConfig.demoLogin) return;
      final gateway = assistantGateway();
      expect(gateway, isA<DemoAssistantGateway>());
      expect(await gateway.history(), isEmpty);
      final reply = await gateway.send('أحجز موعد');
      expect(reply.role, ChatRole.assistant);
      expect(reply.text.startsWith(DemoAssistantGateway.marker), isTrue);
    });

    test('every scripted reply is marked demo', () {
      if (!AppConfig.demoLogin) return;
      for (final q in [
        'ألم في الصدر',
        'زيارتي القادمة',
        'نتائج تحاليلي',
        'أحجز موعد',
        'ايه المواعيد المتاحة',
        'بكام الكشف',
        'أهلا',
        'سؤال عشوائي مش مفهوم',
      ]) {
        expect(DemoAssistantGateway.reply(q).text.startsWith(DemoAssistantGateway.marker), isTrue,
            reason: q);
      }
    });

    test('symptoms get the emergency card, not a booking flow', () {
      if (!AppConfig.demoLogin) return;
      final r = DemoAssistantGateway.reply('عندي ألم في الصدر ومش قادر أتنفس');
      expect(r.emergency, isTrue);
      expect(r.intent, 'emergency');
    });

    test('booking and slots answers carry actions the app can open', () {
      if (!AppConfig.demoLogin) return;
      final book = DemoAssistantGateway.reply('عايز أحجز موعد');
      expect(book.actions.map((a) => a.kind), contains('slots'));
      final slots = DemoAssistantGateway.reply('ايه المواعيد المتاحة؟');
      final action = slots.actions.firstWhere((a) => a.kind == 'slots');
      expect((action.payload['slots'] as List), isNotEmpty);
    });

    test('when it cannot help it says so and offers a doctor', () {
      if (!AppConfig.demoLogin) return;
      final r = DemoAssistantGateway.reply('امتى هتفتح السوق؟');
      expect(r.intent, 'fallback');
      expect(r.text, contains('طبيب'));
      expect(r.actions.map((a) => a.kind), contains('escalate'));
    });
  });
}
