import '../../../core/util/fmt.dart';
import 'discovery_models.dart';

/// Demo data (Fictiva) used when AppConfig.useDemoData is on and the real
/// endpoint is missing or unreachable. Never shown without a "Demo data"
/// label on the screen.
class DiscoveryDemo {
  DiscoveryDemo._();

  static const hospital = Provider(id: 'demo-hospital', name: 'Fictiva Specialist Hospital', slug: 'fictiva-hospital', orgType: 'hospital');
  static const clinics = Provider(id: 'demo-clinic', name: 'Fictiva Clinics', slug: 'fictiva-clinics', orgType: 'clinic');
  static const lab = Provider(id: 'demo-lab', name: 'Fictiva Lab', slug: 'fictiva-lab', orgType: 'laboratory');
  static const providers = [hospital, clinics, lab];

  static const hospitalHours = [
    ('السبت – الأربعاء', 'Sat – Wed', '09:00–21:00'),
    ('الخميس', 'Thu', '09:00–17:00'),
    ('الجمعة', 'Fri', null),
  ];

  static const nakheel = Branch(
    id: 'demo-b-nakheel', providerId: 'demo-hospital', code: 'NAK',
    nameAr: 'فرع النخيل', nameEn: 'Al-Nakheel branch',
    addressAr: '12 شارع فيكتيفا، النخيل، القاهرة', addressEn: '12 Fictiva St, Al-Nakheel, Cairo',
    governorate: 'Cairo', phone: '+20 2 5550 0101', whatsapp: '+20 100 000 0101', hours: hospitalHours,
  );
  static const zamalek = Branch(
    id: 'demo-b-zamalek', providerId: 'demo-hospital', code: 'ZAM',
    nameAr: 'فرع الزمالك', nameEn: 'Zamalek branch',
    addressAr: '5 شارع الجزيرة، الزمالك، القاهرة', addressEn: '5 Gezira St, Zamalek, Cairo',
    governorate: 'Cairo', phone: '+20 2 5550 0102', hours: hospitalHours,
  );
  static const maadi = Branch(
    id: 'demo-b-maadi', providerId: 'demo-lab', code: 'MAA',
    nameAr: 'فرع المعادي', nameEn: 'Maadi branch',
    addressAr: '8 شارع 9، المعادي، القاهرة', addressEn: '8 Road 9, Maadi, Cairo',
    governorate: 'Cairo', phone: '+20 2 5550 0201', hours: hospitalHours,
  );
  static const clinicCairo = Branch(
    id: 'demo-b-clinic-cairo', providerId: 'demo-clinic', code: 'CAI',
    nameAr: 'فرع القاهرة', nameEn: 'Cairo branch',
    addressAr: '3 شارع التحرير، القاهرة', addressEn: '3 Tahrir St, Cairo',
    governorate: 'Cairo', hours: hospitalHours,
  );
  static const clinicGiza = Branch(
    id: 'demo-b-clinic-giza', providerId: 'demo-clinic', code: 'GIZ',
    nameAr: 'فرع الجيزة', nameEn: 'Giza branch',
    addressAr: '20 شارع الهرم، الجيزة', addressEn: '20 Haram St, Giza',
    governorate: 'Giza',
  );
  static const branches = [nakheel, zamalek, maadi, clinicCairo, clinicGiza];

  static List<Branch> branchesOf(String providerId) => branches.where((b) => b.providerId == providerId).toList();

  static const doctors = [
    Doctor(id: 'demo-d-mona', providerId: 'demo-hospital', providerName: 'Fictiva Specialist Hospital', orgType: 'hospital', specialtyCode: 'CARD', specialtyAr: 'أمراض القلب', specialtyEn: 'Cardiology', nameAr: 'د. منى صالح', nameEn: 'Dr. Mona Saleh', fee: '600', years: 12),
    Doctor(id: 'demo-d-hisham', providerId: 'demo-clinic', providerName: 'Fictiva Clinics', orgType: 'clinic', specialtyCode: 'CARD', specialtyAr: 'أمراض القلب', specialtyEn: 'Cardiology', nameAr: 'د. هشام نور', nameEn: 'Dr. Hisham Nour', fee: '450', years: 8),
    Doctor(id: 'demo-d-ahmed', providerId: 'demo-hospital', providerName: 'Fictiva Specialist Hospital', orgType: 'hospital', specialtyCode: 'CARD', specialtyAr: 'أمراض القلب', specialtyEn: 'Cardiology', nameAr: 'د. أحمد فريد', nameEn: 'Dr. Ahmed Farid', fee: '650', years: 15),
    Doctor(id: 'demo-d-karim', providerId: 'demo-clinic', providerName: 'Fictiva Clinics', orgType: 'clinic', specialtyCode: 'DERM', specialtyAr: 'الجلدية', specialtyEn: 'Dermatology', nameAr: 'د. كريم عادل', nameEn: 'Dr. Karim Adel', fee: '450', years: 12),
    Doctor(id: 'demo-d-rania', providerId: 'demo-hospital', providerName: 'Fictiva Specialist Hospital', orgType: 'hospital', specialtyCode: 'CARD', specialtyAr: 'أمراض القلب', specialtyEn: 'Cardiology', nameAr: 'د. رانيا لطفي', nameEn: 'Dr. Rania Lotfy', fee: '550', years: 9, accepting: false),
  ];

  static const _doctorBranch = {
    'demo-d-mona': 'demo-b-nakheel',
    'demo-d-ahmed': 'demo-b-zamalek',
    'demo-d-rania': 'demo-b-nakheel',
    'demo-d-hisham': 'demo-b-clinic-cairo',
    'demo-d-karim': 'demo-b-clinic-giza',
  };

  static String branchOfDoctor(String doctorId) => _doctorBranch[doctorId] ?? 'demo-b-nakheel';
  static Branch branchById(String id) => branches.firstWhere((b) => b.id == id, orElse: () => nakheel);

  static const departments = [
    Department('dept-internal', 'الباطنة', 'Internal medicine', 'تشخيص وعلاج الأمراض الباطنية للكبار.', 'Diagnosis and treatment of adult internal conditions.', [
      Specialty('CARD', 'أمراض القلب', 'Cardiology', 6),
      Specialty('GAST', 'الجهاز الهضمي', 'Gastroenterology', 2),
      Specialty('ENDO', 'الغدد الصماء', 'Endocrinology', 3),
      Specialty('PULM', 'الصدر', 'Pulmonology', 2),
    ]),
    Department('dept-cardio', 'القلب والأوعية الدموية', 'Heart and vessels', 'تشخيص وعلاج أمراض القلب للكبار، ومتابعة ضغط الدم وفحوصات القلب.', 'Diagnosis and care for adult heart conditions, blood pressure follow-up and heart tests.', [
      Specialty('CARD', 'أمراض القلب', 'Cardiology', 6),
      Specialty('CARD-TEST', 'فحوصات القلب', 'Heart tests', 2, icon: 'pulse'),
      Specialty('CARD-SURG', 'جراحة القلب', 'Cardiac surgery', 3, icon: 'steth'),
    ]),
    Department('dept-peds', 'الأطفال', 'Pediatrics', 'رعاية الأطفال من الولادة حتى 16 سنة.', 'Care for children from birth to 16 years.', [
      Specialty('PEDS', 'طب الأطفال', 'Pediatrics', 2),
    ], branchOnly: 'فرع النخيل'),
  ];

  static const popularSpecialties = [
    Specialty('CARD', 'أمراض القلب', 'Cardiology', 0),
    Specialty('DERM', 'الجلدية', 'Dermatology', 0),
    Specialty('PEDS', 'الأطفال', 'Pediatrics', 0),
    Specialty('ORTH', 'العظام', 'Orthopedics', 0),
    Specialty('OBGYN', 'النساء والتوليد', 'Obstetrics and gynecology', 0),
  ];

  static const services = [
    ServiceItem('كشف', 'Consultation', 600, 15),
    ServiceItem('متابعة', 'Follow-up', 300, 15),
    ServiceItem('رسم القلب بالموجات', 'Echocardiogram', 900, 30),
  ];

  static const labTests = [
    LabTest(id: 'demo-t-lipid', nameAr: 'صورة دهون الدم', nameEn: 'Lipid panel', price: 350, minutes: 15,
        prepAr: ['صيام 10 إلى 12 ساعة قبل سحب العينة.', 'يُسمح بشرب الماء فقط.', 'أحضر قائمة أدويتك الحالية.'],
        prepEn: ['Fast for 10 to 12 hours before the sample.', 'Water only is allowed.', 'Bring your current medicine list.']),
    LabTest(id: 'demo-t-cbc', nameAr: 'صورة دم كاملة', nameEn: 'Complete blood count', price: 180, minutes: 10),
    LabTest(id: 'demo-t-glucose', nameAr: 'سكر صائم', nameEn: 'Fasting glucose', price: 90, minutes: 10,
        prepAr: ['صيام 8 ساعات قبل سحب العينة.'], prepEn: ['Fast for 8 hours before the sample.']),
    LabTest(id: 'demo-t-kidney', nameAr: 'وظائف الكلى', nameEn: 'Kidney function', price: 260, minutes: 15),
  ];

  /// Demo availability: the next 10 days except Fridays. The mix of times
  /// varies by day so the picker shows realistic gaps.
  static List<Slot> slots({String? doctorId, String? branchId, String? providerId, String? orgType}) {
    final out = <Slot>[];
    final today = DateTime.now();
    final base = DateTime(today.year, today.month, today.day);
    final targets = <(String?, Branch)>[];
    if (doctorId != null) {
      targets.add((doctorId, branchById(branchOfDoctor(doctorId))));
    } else if (orgType == 'laboratory' || providerId == 'demo-lab' || branchId == 'demo-b-maadi') {
      targets.add((null, maadi));
    } else {
      for (final d in doctors) {
        if (providerId != null && d.providerId != providerId) continue;
        if (!d.accepting) continue;
        targets.add((d.id, branchById(branchOfDoctor(d.id))));
      }
    }
    for (final t in targets) {
      if (branchId != null && t.$2.id != branchId) continue;
      final doc = t.$1 == null ? null : doctors.firstWhere((d) => d.id == t.$1);
      final prov = providers.firstWhere((p) => p.id == t.$2.providerId);
      for (var i = 0; i < 10; i++) {
        final day = base.add(Duration(days: i));
        if (day.weekday == DateTime.friday) continue;
        final times = _times((day.day + (doctorId?.length ?? 3)) % 4, t.$1 == null);
        for (final tm in times) {
          final h = int.parse(tm.split(':')[0]);
          final m = int.parse(tm.split(':')[1]);
          final len = t.$1 == null ? 15 : 15;
          final endMin = h * 60 + m + len;
          out.add(Slot(
            id: 'demo-s-${t.$1 ?? 'lab'}-${Fmt.iso(day)}-$tm',
            providerId: prov.id, providerName: prov.name, orgType: prov.orgType,
            branchId: t.$2.id, branchAr: t.$2.nameAr, branchEn: t.$2.nameEn, governorate: t.$2.governorate,
            doctorId: doc?.id, doctorAr: doc?.nameAr, doctorEn: doc?.nameEn,
            specialtyAr: doc?.specialtyAr, specialtyEn: doc?.specialtyEn,
            date: day, start: tm,
            end: '${(endMin ~/ 60).toString().padLeft(2, '0')}:${(endMin % 60).toString().padLeft(2, '0')}',
          ));
        }
      }
    }
    return out;
  }

  static List<String> _times(int variant, bool lab) {
    const sets = [
      ['09:30', '10:15', '11:00', '11:45', '12:15', '13:00', '14:45', '16:00', '17:15', '18:00', '19:45'],
      ['09:00', '09:15', '10:30', '12:00', '12:45', '13:30', '15:15', '17:30'],
      ['09:30', '11:00', '11:45', '13:00', '16:00', '18:30'],
      ['10:15', '11:00', '12:15', '14:45', '17:15', '19:00'],
    ];
    return sets[variant];
  }
}
