import 'reception_models.dart';

/// The demo desk of one facility. Dates are built around the real "today" so
/// the board is never empty, and every screen that reads it shows the
/// "Demo data" label. --dart-define=DEMO_DATA=false turns the sample off.
class ReceptionDemo {
  ReceptionDemo._();

  static const doctors = <DeskDoctor>[
    DeskDoctor('d-mona', 'د. منى صالح', 'أمراض القلب'),
    DeskDoctor('d-ahmed', 'د. أحمد فريد', 'أمراض القلب'),
    DeskDoctor('d-karim', 'د. كريم عادل', 'الجلدية'),
    DeskDoctor('d-hisham', 'د. هشام نور', 'الباطنة'),
  ];

  static const branches = <String>['فرع النخيل', 'فرع الزمالك'];

  /// Patients the desk can search for when it registers a walk-in.
  static const patients = <DeskPatient>[
    DeskPatient('P-10231', 'منى عبد الرحمن', '+20 100 111 2233'),
    DeskPatient('P-10244', 'أحمد سمير', '+20 100 222 3344'),
    DeskPatient('P-10258', 'سلمى فؤاد', '+20 100 333 4455'),
    DeskPatient('P-10261', 'كريم منصور', '+20 100 444 5566'),
    DeskPatient('P-10277', 'هدى لطفي', '+20 100 555 6677'),
    DeskPatient('P-10290', 'يوسف إبراهيم', '+20 100 666 7788'),
    DeskPatient('P-10302', 'نور الشربيني', '+20 100 777 8899'),
  ];

  /// Seeded appointments and escalations for [deskDay] and the days after it.
  static List<DeskAppointment> appointments(DateTime deskDay, DateTime today) {
    DateTime at(int addDays) => deskDay.add(Duration(days: addDays));
    DateTime stamp(int addDays, int hour, int minute) =>
        DateTime(at(addDays).year, at(addDays).month, at(addDays).day, hour, minute);
    final started = DateTime(today.year, today.month, today.day, 8, 45);

    return [
      DeskAppointment(
        id: 'MM-2401-8842',
        encounter: 'ENC-2401-118',
        patientId: 'P-10231',
        patientName: 'منى عبد الرحمن',
        patientPhone: '+20 100 111 2233',
        doctorId: 'd-mona',
        doctorName: 'د. منى صالح',
        specialty: 'أمراض القلب',
        branch: 'فرع النخيل',
        date: at(0),
        time: '09:00',
        status: DeskStatus.confirmed,
        history: [
          DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض', note: 'طلب حجز جديد'),
          DeskEvent(status: DeskStatus.confirmed, at: started.add(const Duration(minutes: 20)), by: 'الاستقبال'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8843',
        encounter: 'ENC-2401-119',
        patientId: 'P-10244',
        patientName: 'أحمد سمير',
        patientPhone: '+20 100 222 3344',
        doctorId: 'd-mona',
        doctorName: 'د. منى صالح',
        specialty: 'أمراض القلب',
        branch: 'فرع النخيل',
        date: at(0),
        time: '09:30',
        status: DeskStatus.confirmed,
        history: [
          DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض'),
          DeskEvent(status: DeskStatus.confirmed, at: started.add(const Duration(minutes: 25)), by: 'الاستقبال'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8851',
        encounter: 'ENC-2401-120',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        patientPhone: '+20 100 333 4455',
        doctorId: 'd-ahmed',
        doctorName: 'د. أحمد فريد',
        specialty: 'أمراض القلب',
        branch: 'فرع الزمالك',
        date: at(0),
        time: '10:15',
        status: DeskStatus.pending,
        history: [DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض')],
      ),
      DeskAppointment(
        id: 'MM-2401-8860',
        encounter: 'ENC-2401-121',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        patientPhone: '+20 100 444 5566',
        doctorId: 'd-ahmed',
        doctorName: 'د. أحمد فريد',
        specialty: 'أمراض القلب',
        branch: 'فرع الزمالك',
        date: at(0),
        time: '10:45',
        status: DeskStatus.checkedIn,
        history: [
          DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض'),
          DeskEvent(status: DeskStatus.confirmed, at: started.add(const Duration(minutes: 10)), by: 'الاستقبال'),
          DeskEvent(status: DeskStatus.checkedIn, at: stamp(0, 10, 38), by: 'الاستقبال', note: 'وصل المريض'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8830',
        encounter: 'ENC-2401-115',
        patientId: 'P-10277',
        patientName: 'هدى لطفي',
        patientPhone: '+20 100 555 6677',
        doctorId: 'd-karim',
        doctorName: 'د. كريم عادل',
        specialty: 'الجلدية',
        branch: 'فرع النخيل',
        date: at(0),
        time: '11:30',
        status: DeskStatus.completed,
        history: [
          DeskEvent(status: DeskStatus.confirmed, at: started, by: 'الاستقبال'),
          DeskEvent(status: DeskStatus.checkedIn, at: stamp(0, 11, 25), by: 'الاستقبال'),
          DeskEvent(status: DeskStatus.completed, at: stamp(0, 11, 58), by: 'الاستقبال', note: 'اكتملت الزيارة'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8874',
        encounter: 'ENC-2401-124',
        patientId: 'P-10290',
        patientName: 'يوسف إبراهيم',
        patientPhone: '+20 100 666 7788',
        doctorId: 'd-ahmed',
        doctorName: 'د. أحمد فريد',
        specialty: 'أمراض القلب',
        branch: 'فرع الزمالك',
        date: at(0),
        time: '12:00',
        status: DeskStatus.confirmed,
        online: true,
        history: [DeskEvent(status: DeskStatus.confirmed, at: started, by: 'الاستقبال')],
      ),
      DeskAppointment(
        id: 'MM-2401-8809',
        encounter: 'ENC-2401-110',
        patientId: 'P-10302',
        patientName: 'نور الشربيني',
        patientPhone: '+20 100 777 8899',
        doctorId: 'd-mona',
        doctorName: 'د. منى صالح',
        specialty: 'أمراض القلب',
        branch: 'فرع النخيل',
        date: at(0),
        time: '12:30',
        status: DeskStatus.cancelled,
        cancelReasonCode: 'patient-asked',
        cancelNote: 'اتصل المريض صباحًا',
        history: [
          DeskEvent(status: DeskStatus.confirmed, at: started, by: 'الاستقبال'),
          DeskEvent(status: DeskStatus.cancelled, at: stamp(0, 8, 20), by: 'الاستقبال', note: 'طلب المريض الإلغاء'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8880',
        encounter: 'ENC-2401-125',
        patientId: 'P-10231',
        patientName: 'منى عبد الرحمن',
        patientPhone: '+20 100 111 2233',
        doctorId: 'd-karim',
        doctorName: 'د. كريم عادل',
        specialty: 'الجلدية',
        branch: 'فرع النخيل',
        date: at(0),
        time: '13:00',
        status: DeskStatus.confirmed,
        walkIn: true,
        fromPatientApp: false,
        history: [
          DeskEvent(status: DeskStatus.confirmed, at: stamp(0, 12, 40), by: 'الاستقبال', note: 'زائر بدون موعد'),
        ],
      ),
      DeskAppointment(
        id: 'MM-2401-8891',
        encounter: 'ENC-2401-130',
        patientId: 'P-10244',
        patientName: 'أحمد سمير',
        patientPhone: '+20 100 222 3344',
        doctorId: 'd-mona',
        doctorName: 'د. منى صالح',
        specialty: 'أمراض القلب',
        branch: 'فرع النخيل',
        date: at(1),
        time: '09:30',
        status: DeskStatus.confirmed,
        history: [DeskEvent(status: DeskStatus.confirmed, at: started, by: 'الاستقبال')],
      ),
      DeskAppointment(
        id: 'MM-2401-8892',
        encounter: 'ENC-2401-131',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        patientPhone: '+20 100 333 4455',
        doctorId: 'd-hisham',
        doctorName: 'د. هشام نور',
        specialty: 'الباطنة',
        branch: 'فرع الزمالك',
        date: at(1),
        time: '11:00',
        status: DeskStatus.confirmed,
        history: [DeskEvent(status: DeskStatus.confirmed, at: started, by: 'الاستقبال')],
      ),
      DeskAppointment(
        id: 'MM-2401-8897',
        encounter: 'ENC-2401-134',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        patientPhone: '+20 100 444 5566',
        doctorId: 'd-hisham',
        doctorName: 'د. هشام نور',
        specialty: 'الباطنة',
        branch: 'فرع الزمالك',
        date: at(1),
        time: '15:00',
        status: DeskStatus.pending,
        history: [DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض')],
      ),
      DeskAppointment(
        id: 'MM-2401-8901',
        encounter: 'ENC-2401-137',
        patientId: 'P-10277',
        patientName: 'هدى لطفي',
        patientPhone: '+20 100 555 6677',
        doctorId: 'd-karim',
        doctorName: 'د. كريم عادل',
        specialty: 'الجلدية',
        branch: 'فرع النخيل',
        date: at(2),
        time: '10:00',
        status: DeskStatus.pending,
        history: [DeskEvent(status: DeskStatus.pending, at: started, by: 'تطبيق المريض')],
      ),
    ];
  }

  static List<DeskEscalation> escalations(DateTime deskDay) {
    DateTime at(int hour, int minute) =>
        DateTime(deskDay.year, deskDay.month, deskDay.day, hour, minute);

    return [
      DeskEscalation(
        ref: 'ESC-1042',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        topic: 'booking',
        note: 'عايزة تغيّر موعد بكرة الصبح لآخر اليوم.',
        receivedAt: at(9, 20),
        status: EscStatus.open,
        history: [
          EscEvent(status: EscStatus.open, at: at(9, 20), by: 'المساعد التجريبي'),
        ],
      ),
      DeskEscalation(
        ref: 'ESC-1041',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        topic: 'unanswered',
        note: 'سأل عن أوراق التأمين المطلوبة قبل الزيارة.',
        receivedAt: at(9, 5),
        status: EscStatus.assigned,
        assignee: 'داليا نبيل',
        history: [
          EscEvent(status: EscStatus.open, at: at(9, 5), by: 'المساعد التجريبي'),
          EscEvent(status: EscStatus.assigned, at: at(9, 12), by: 'داليا نبيل'),
        ],
      ),
      DeskEscalation(
        ref: 'ESC-1039',
        patientId: 'P-10290',
        patientName: 'يوسف إبراهيم',
        topic: 'access',
        note: 'مش قادر يدخل على حسابه بعد تغيير رقم الهاتف.',
        receivedAt: at(8, 40),
        status: EscStatus.resolved,
        assignee: 'داليا نبيل',
        resolution: 'تم تحديث رقم الهاتف وإعادة تفعيل الحساب.',
        history: [
          EscEvent(status: EscStatus.open, at: at(8, 40), by: 'المساعد التجريبي'),
          EscEvent(status: EscStatus.assigned, at: at(8, 45), by: 'داليا نبيل'),
          EscEvent(status: EscStatus.resolved, at: at(9, 2), by: 'داليا نبيل', note: 'تم تحديث رقم الهاتف'),
        ],
      ),
    ];
  }
}

/// A patient the desk can find by name, id or phone.
class DeskPatient {
  const DeskPatient(this.id, this.name, this.phone);
  final String id;
  final String name;
  final String phone;
}
