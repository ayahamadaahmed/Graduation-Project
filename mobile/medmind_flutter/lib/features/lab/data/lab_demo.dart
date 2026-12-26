import 'lab_models.dart';

/// The demo laboratory: bookings for the desk day, specimens at every stage
/// and reports at every step of the release cycle. Every screen that reads it
/// carries the "Demo data" label.
class LabDemo {
  LabDemo._();

  /// The signed-in lab user. The staff profile has no reviewer flag yet, so
  /// the demo signs in as a diagnostic reviewer.
  static const userId = 'STF-LAB-01';
  static const userName = 'هبة سامي';
  static const isReviewer = true;

  static const colleagueId = 'STF-LAB-02';
  static const colleagueName = 'منى فتحي';

  static List<LabBooking> bookings(DateTime today) {
    DateTime at(int addDays) => today.add(Duration(days: addDays));
    DateTime stamp(int addDays, int hour, int minute) =>
        DateTime(at(addDays).year, at(addDays).month, at(addDays).day, hour, minute);

    Specimen collected(String barcode, String type, DateTime when, {bool inProgress = false, bool resulted = false}) =>
        Specimen(
          status: resulted
              ? SpecimenStatus.resulted
              : inProgress
                  ? SpecimenStatus.inProgress
                  : SpecimenStatus.collected,
          barcode: barcode,
          typeId: type,
          collectedAt: when,
          history: [
            SpecimenEvent(
                status: SpecimenStatus.collected,
                at: when,
                by: userName,
                note: '${specimenTypeLabel(type, false)} · barcode $barcode'),
            if (inProgress || resulted)
              SpecimenEvent(status: SpecimenStatus.inProgress, at: when.add(const Duration(minutes: 12)), by: userName),
            if (resulted)
              SpecimenEvent(status: SpecimenStatus.resulted, at: when.add(const Duration(minutes: 40)), by: userName),
          ],
        );

    return [
      LabBooking(
        id: 'LB-5001',
        encounter: 'ENC-3301-041',
        patientId: 'P-10231',
        patientName: 'منى عبد الرحمن',
        testName: 'صورة دم كاملة',
        branch: 'فرع المعادي',
        date: at(0),
        time: '09:15',
        status: LabApptStatus.checkedIn,
      ),
      LabBooking(
        id: 'LB-5002',
        encounter: 'ENC-3301-042',
        patientId: 'P-10244',
        patientName: 'أحمد سمير',
        testName: 'سكر صائم',
        branch: 'فرع المعادي',
        date: at(0),
        time: '09:45',
        status: LabApptStatus.checkedIn,
      ),
      LabBooking(
        id: 'LB-5003',
        encounter: 'ENC-3301-043',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        testName: 'صورة دهون الدم',
        branch: 'فرع المعادي',
        date: at(0),
        time: '10:10',
        status: LabApptStatus.checkedIn,
        specimen: collected('NDL-0010', 'blood-serum', stamp(0, 10, 20)),
      ),
      LabBooking(
        id: 'LB-5004',
        encounter: 'ENC-3301-044',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        testName: 'وظائف الكلى',
        branch: 'فرع المعادي',
        date: at(0),
        time: '10:40',
        status: LabApptStatus.checkedIn,
        specimen: collected('NDL-0011', 'blood-serum', stamp(0, 10, 45), inProgress: true, resulted: true),
      ),
      LabBooking(
        id: 'LB-5005',
        encounter: 'ENC-3301-045',
        patientId: 'P-10277',
        patientName: 'هدى لطفي',
        testName: 'صورة دم كاملة',
        branch: 'فرع المعادي',
        date: at(0),
        time: '11:20',
        status: LabApptStatus.confirmed,
      ),
      LabBooking(
        id: 'LB-5006',
        encounter: 'ENC-3301-046',
        patientId: 'P-10290',
        patientName: 'يوسف إبراهيم',
        testName: 'سكر صائم',
        branch: 'فرع المعادي',
        date: at(0),
        time: '12:00',
        status: LabApptStatus.pending,
      ),
      LabBooking(
        id: 'LB-5007',
        encounter: 'ENC-3301-047',
        patientId: 'P-10302',
        patientName: 'نور الشربيني',
        testName: 'صورة دهون الدم',
        branch: 'فرع المعادي',
        date: at(1),
        time: '09:30',
        status: LabApptStatus.confirmed,
      ),
      LabBooking(
        id: 'LB-5008',
        encounter: 'ENC-3301-048',
        patientId: 'P-10231',
        patientName: 'منى عبد الرحمن',
        testName: 'وظائف الكلى',
        branch: 'فرع المعادي',
        date: at(0),
        time: '13:00',
        status: LabApptStatus.confirmed,
      ),
      LabBooking(
        id: 'LB-5012',
        encounter: 'ENC-3301-049',
        patientId: 'P-10277',
        patientName: 'هدى لطفي',
        testName: 'وظائف الكلى',
        branch: 'فرع المعادي',
        date: at(0),
        time: '11:50',
        status: LabApptStatus.checkedIn,
        specimen: collected('NDL-0012', 'blood-serum', stamp(0, 11, 55)),
      ),
      LabBooking(
        id: 'LB-4980',
        encounter: 'ENC-3300-512',
        patientId: 'P-10244',
        patientName: 'أحمد سمير',
        testName: 'صورة دهون الدم',
        branch: 'فرع المعادي',
        date: at(-1),
        time: '10:00',
        status: LabApptStatus.completed,
        specimen: collected('NDL-0992', 'blood-serum', stamp(-1, 10, 10), inProgress: true, resulted: true),
      ),
      LabBooking(
        id: 'LB-4975',
        encounter: 'ENC-3300-498',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        testName: 'صورة دم كاملة',
        branch: 'فرع المعادي',
        date: at(-2),
        time: '09:20',
        status: LabApptStatus.completed,
        specimen: collected('NDL-0981', 'blood-edta', stamp(-2, 9, 30), inProgress: true, resulted: true),
      ),
      LabBooking(
        id: 'LB-4970',
        encounter: 'ENC-3300-470',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        testName: 'سكر صائم',
        branch: 'فرع المعادي',
        date: at(-3),
        time: '11:10',
        status: LabApptStatus.completed,
        specimen: collected('NDL-0970', 'blood-serum', stamp(-3, 11, 20), inProgress: true, resulted: true),
      ),
    ];
  }

  static List<LabResult> results(DateTime today) {
    DateTime at(int addDays) => today.add(Duration(days: addDays));
    DateTime stamp(int addDays, int hour, int minute) =>
        DateTime(at(addDays).year, at(addDays).month, at(addDays).day, hour, minute);

    LabReportEvent entry(LabReportStatus status, DateTime when, String by, String? note) =>
        LabReportEvent(status: status, at: when, by: by, note: note);

    return [
      // A colleague entered it, so this reviewer can approve or return it.
      LabResult(
        id: 'LR-101',
        bookingId: 'LB-5004',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        testName: 'وظائف الكلى',
        encounter: 'ENC-3301-044',
        specimenBarcode: 'NDL-0011',
        date: at(0),
        status: LabReportStatus.underReview,
        authorId: colleagueId,
        authorName: colleagueName,
        submittedById: colleagueId,
        submittedByName: colleagueName,
        rows: const [
          AnalyteRow(test: 'Creatinine', value: '1.0', unit: 'mg/dL', range: '0.6–1.2', flag: 'N'),
          AnalyteRow(test: 'Urea', value: '32', unit: 'mg/dL', range: '15–45', flag: 'N'),
        ],
        comment: 'العينة مصل. القيم كما صدرت من الجهاز.',
        history: [
          entry(LabReportStatus.draft, stamp(0, 10, 52), colleagueName, 'حفظ المسودة'),
          entry(LabReportStatus.underReview, stamp(0, 11, 5), colleagueName, 'أُرسلت للمراجعة'),
        ],
      ),
      // Reviewed and waiting for this reviewer to release it.
      LabResult(
        id: 'LR-102',
        bookingId: 'LB-4980',
        patientId: 'P-10244',
        patientName: 'أحمد سمير',
        testName: 'صورة دهون الدم',
        encounter: 'ENC-3300-512',
        specimenBarcode: 'NDL-0992',
        date: at(-1),
        status: LabReportStatus.reviewed,
        authorId: colleagueId,
        authorName: colleagueName,
        submittedById: colleagueId,
        submittedByName: colleagueName,
        reviewedByName: 'د. سامح فؤاد',
        rows: const [
          AnalyteRow(test: 'Total cholesterol', value: '210', unit: 'mg/dL', range: '<200', flag: 'H'),
          AnalyteRow(test: 'LDL', value: '130', unit: 'mg/dL', range: '<130', flag: 'H'),
          AnalyteRow(test: 'HDL', value: '45', unit: 'mg/dL', range: '>40', flag: 'N'),
          AnalyteRow(test: 'Triglycerides', value: '150', unit: 'mg/dL', range: '<150', flag: 'N'),
        ],
        history: [
          entry(LabReportStatus.draft, stamp(-1, 10, 20), colleagueName, 'حفظ المسودة'),
          entry(LabReportStatus.underReview, stamp(-1, 10, 35), colleagueName, 'أُرسلت للمراجعة'),
          entry(LabReportStatus.reviewed, stamp(-1, 12, 10), 'د. سامح فؤاد', 'تمت المراجعة · لم تصدر'),
        ],
      ),
      // This user's own draft: they can edit and submit it, but not review it.
      LabResult(
        id: 'LR-103',
        bookingId: 'LB-5003',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        testName: 'صورة دهون الدم',
        encounter: 'ENC-3301-043',
        specimenBarcode: 'NDL-0010',
        date: at(0),
        status: LabReportStatus.draft,
        authorId: userId,
        authorName: userName,
        rows: const [
          AnalyteRow(test: 'Total cholesterol', value: '186', unit: 'mg/dL', range: '<200', flag: 'N'),
          AnalyteRow(test: 'LDL', value: '112', unit: 'mg/dL', range: '<130', flag: 'N'),
        ],
        history: [entry(LabReportStatus.draft, stamp(0, 10, 32), userName, 'حفظ المسودة')],
      ),
      // Released two days ago.
      LabResult(
        id: 'LR-104',
        bookingId: 'LB-4975',
        patientId: 'P-10258',
        patientName: 'سلمى فؤاد',
        testName: 'صورة دم كاملة',
        encounter: 'ENC-3300-498',
        specimenBarcode: 'NDL-0981',
        date: at(-2),
        status: LabReportStatus.released,
        authorId: colleagueId,
        authorName: colleagueName,
        submittedById: colleagueId,
        submittedByName: colleagueName,
        reviewedByName: 'د. سامح فؤاد',
        releasedByName: 'د. سامح فؤاد',
        rows: const [
          AnalyteRow(test: 'Haemoglobin', value: '13.2', unit: 'g/dL', range: '13–17', flag: 'N'),
          AnalyteRow(test: 'WBC', value: '6.8', unit: '10³/µL', range: '4–11', flag: 'N'),
          AnalyteRow(test: 'Platelets', value: '250', unit: '10³/µL', range: '150–450', flag: 'N'),
        ],
        history: [
          entry(LabReportStatus.draft, stamp(-2, 9, 50), colleagueName, 'حفظ المسودة'),
          entry(LabReportStatus.underReview, stamp(-2, 10, 5), colleagueName, 'أُرسلت للمراجعة'),
          entry(LabReportStatus.reviewed, stamp(-2, 12, 30), 'د. سامح فؤاد', 'تمت المراجعة'),
          entry(LabReportStatus.released, stamp(-2, 12, 40), 'د. سامح فؤاد', 'صدرت للمريض'),
        ],
      ),
      // Returned to this user for correction.
      LabResult(
        id: 'LR-105',
        bookingId: 'LB-4970',
        patientId: 'P-10261',
        patientName: 'كريم منصور',
        testName: 'سكر صائم',
        encounter: 'ENC-3300-470',
        specimenBarcode: 'NDL-0970',
        date: at(-3),
        status: LabReportStatus.draft,
        authorId: userId,
        authorName: userName,
        submittedById: userId,
        submittedByName: userName,
        returnedReason: 'الوحدة مكتوبة خطأ — اكتب mg/dL بدل mg/dl.',
        returnedBy: 'د. سامح فؤاد',
        rows: const [
          AnalyteRow(test: 'Fasting glucose', value: '96', unit: 'mg/dl', range: '70–100', flag: 'N'),
        ],
        history: [
          entry(LabReportStatus.draft, stamp(-3, 11, 15), userName, 'حفظ المسودة'),
          entry(LabReportStatus.underReview, stamp(-3, 11, 30), userName, 'أُرسلت للمراجعة'),
          entry(LabReportStatus.draft, stamp(-3, 13, 5), 'د. سامح فؤاد', 'أعيدت للتصحيح · الوحدة مكتوبة خطأ'),
        ],
      ),
    ];
  }
}
