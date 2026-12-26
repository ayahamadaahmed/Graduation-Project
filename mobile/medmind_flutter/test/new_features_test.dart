import 'package:flutter_test/flutter_test.dart';
import 'package:medmind_flutter/core/network/api_exception.dart';
import 'package:medmind_flutter/features/ai_reports/data/ai_report_models.dart';
import 'package:medmind_flutter/features/assistant/data/assistant_gateway.dart';
import 'package:medmind_flutter/features/teleconsult/data/teleconsult_models.dart';

/// JSON parsing for the three new features, plus the assistant gateway choice.
/// No network: the shapes here are the ones the screens read.
void main() {
  group('teleconsult', () {
    test('access parses the backend token payload', () {
      final a = TeleconsultAccess.fromJson({
        'livekit_url': 'wss://rtc.example.test',
        'room_name': 'visit-1',
        'token': 'short-lived-token',
        'role': 'patient',
        'identity': 'p-1',
        'expires_at': '2026-12-26T18:30:00Z',
      });
      expect(a.livekitUrl, 'wss://rtc.example.test');
      expect(a.roomName, 'visit-1');
      expect(a.isUsable, isTrue);
      expect(a.expiresAt, isNotNull);
    });

    test('access without a token is not usable', () {
      final a = TeleconsultAccess.fromJson({'room_name': 'visit-1'});
      expect(a.isUsable, isFalse);
    });

    test('consent status maps the wire values', () {
      expect(ConsentStatus.fromWire('accepted'), ConsentStatus.accepted);
      expect(ConsentStatus.fromWire('declined'), ConsentStatus.declined);
      expect(ConsentStatus.fromWire(null), ConsentStatus.pending);
      expect(ConsentStatus.accepted.wire, 'accepted');
    });

    test('visit parses the hub row', () {
      final v = TeleconsultVisit.fromJson({
        'appointment_id': 'APT-1',
        'counterpart_name': 'Dr. Mona',
        'date': '2026-12-26',
        'start': '18:30',
        'branch_ar': 'فرع',
        'branch_en': 'Branch',
        'confirmed': true,
        'consent': 'accepted',
      });
      expect(v.appointmentId, 'APT-1');
      expect(v.counterpart, 'Dr. Mona');
      expect(v.start, '18:30');
      expect(v.consent, ConsentStatus.accepted);
      expect(v.past, isFalse);
    });
  });

  group('ai reports', () {
    test('report parses the SOAP object and the review state', () {
      final r = AiReport.fromJson({
        'id': 'r1',
        'encounter_id': 'ENC-1',
        'patient_id': 'p1',
        'patient_name': 'منى',
        'status': 'draft',
        'confidence': 0.82,
        'warnings': ['one', 'two'],
        'model_version': 'notes-0.4',
        'version': 3,
        'soap': {
          'subjective': 'S',
          'objective': 'O',
          'assessment': 'A',
          'plan': 'P',
        },
      });
      expect(r.status, AiReportStatus.draft);
      expect(r.isDraft, isTrue);
      expect(r.soap.assessment, 'A');
      expect(r.warnings.length, 2);
      expect(r.confidence, 0.82);
      expect(r.version, 3);
    });

    test('a rejected report keeps its reason and is not a draft', () {
      final r = AiReport.fromJson({'id': 'r2', 'status': 'rejected', 'rejection_reason': 'wrong plan'});
      expect(r.isDraft, isFalse);
      expect(r.status, AiReportStatus.rejected);
      expect(r.rejectionReason, 'wrong plan');
    });

    test('soap round-trips through json', () {
      const s = Soap(subjective: 'a', objective: 'b', assessment: 'c', plan: 'd');
      final back = Soap.fromJson(s.toJson());
      expect(back, s);
    });
  });

  group('assistant gateway', () {
    test('an empty AI address selects the unavailable gateway', () {
      // AppConfig.agentBaseUrl is empty unless --dart-define sets it.
      expect(assistantGateway(), isA<UnavailableGateway>());
    });

    test('the unavailable gateway refuses instead of inventing a reply', () async {
      const g = UnavailableGateway();
      await expectLater(
        g.send('hello'),
        throwsA(isA<ApiException>().having((e) => e.code, 'code', 'assistant-not-configured')),
      );
    });
  });
}
