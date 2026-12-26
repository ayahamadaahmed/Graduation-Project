import 'doctor_models.dart';

/// Demo data for the doctor side. Every screen that reads it shows the
/// "Demo data" badge, and --dart-define=DEMO_DATA=false turns it off.
class DoctorDemo {
  DoctorDemo._();

  static const today = <TodayItem>[
    TodayItem(
        time: '09:00',
        patientName: 'منى عبد الرحمن',
        service: 'استشارة باطنة',
        status: 'confirmed',
        reference: 'MM-2401-8842'),
    TodayItem(
        time: '09:30',
        patientName: 'أحمد سمير',
        service: 'متابعة ضغط',
        status: 'confirmed',
        reference: 'MM-2401-8843'),
    TodayItem(
        time: '10:15',
        patientName: 'سلمى فؤاد',
        service: 'استشارة أولى',
        status: 'pending',
        reference: 'MM-2401-8851'),
    TodayItem(
        time: '11:00',
        patientName: 'كريم منصور',
        service: 'متابعة تحاليل',
        status: 'confirmed',
        reference: 'MM-2401-8860'),
    TodayItem(
        time: '12:30',
        patientName: 'هدى لطفي',
        service: 'استشارة جلدية',
        status: 'cancelled',
        reference: 'MM-2401-8862'),
  ];

  static const bookedSlots = <String>[
    '09:00 · منى عبد الرحمن',
    '09:30 · أحمد سمير',
    '10:15 · سلمى فؤاد',
    '11:00 · كريم منصور',
  ];

  static const referrals = <ReferralItem>[
    ReferralItem(
        id: 'demo-ref-1',
        serviceRequestId: 'demo-req-1',
        destinationProviderId: 'معمل النور',
        status: 'sent',
        createdAt: '2026-12-20T10:20:00',
        authorizationReference: 'AUTH-77-1021'),
    ReferralItem(
        id: 'demo-ref-2',
        serviceRequestId: 'demo-req-2',
        destinationProviderId: 'مركز الأشعة',
        status: 'accepted',
        createdAt: '2026-12-18T14:05:00',
        authorizationReference: 'AUTH-77-0988',
        acceptedAt: '2026-12-18T16:40:00'),
  ];

  static const inbox = <Map<String, String>>[
    {
      'title': 'نتيجة تحليل جاهزة',
      'body': 'صدرت نتيجة تحليل صورة دم كاملة للمريضة منى عبد الرحمن.',
      'at': 'اليوم 10:42',
    },
    {
      'title': 'إحالة تم قبولها',
      'body': 'قبل معمل النور إحالة المريض أحمد سمير.',
      'at': 'أمس 16:40',
    },
    {
      'title': 'موعد جديد',
      'body': 'أضاف الاستقبال موعدًا جديدًا الساعة ١٢:٣٠.',
      'at': 'أمس 09:12',
    },
  ];
}
