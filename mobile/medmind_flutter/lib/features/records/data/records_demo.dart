import 'records_models.dart';

/// Demo records (SAMPLE DATA, not clinical) so the screens can be reviewed
/// before the backend has released records for a test patient.
class RecordsDemo {
  RecordsDemo._();
  static DateTime _d(int m, int d) => DateTime(2026, m, d);

  static final timeline = [
    RecordItem(id: 'demo-r-lipid', kind: RecordKind.lab, title: 'صورة دهون الدم', provider: 'معمل فيكتيفا · المعادي', date: _d(11, 28), reportId: 'demo-r-lipid'),
    RecordItem(id: 'demo-n-1', kind: RecordKind.note, title: 'ملاحظة الطبيب', provider: 'مستشفى فيكتيفا', date: _d(11, 14)),
    RecordItem(id: 'demo-v-1', kind: RecordKind.visit, title: 'زيارة عيادة القلب', provider: 'مستشفى فيكتيفا', date: _d(11, 14)),
    RecordItem(id: 'demo-r-xray', kind: RecordKind.imaging, title: 'أشعة على الصدر', provider: 'مركز فيكتيفا للأشعة', date: _d(10, 3), reportId: 'demo-r-xray'),
  ];

  static final reports = [
    RecordItem(id: 'demo-r-lipid', kind: RecordKind.lab, title: 'صورة دهون الدم', provider: 'معمل فيكتيفا · المعادي', date: _d(11, 28), reportId: 'demo-r-lipid'),
    RecordItem(id: 'demo-r-cbc', kind: RecordKind.lab, title: 'صورة دم كاملة', provider: 'معمل فيكتيفا · 2 نوفمبر · مراجعة 2', date: _d(11, 2), amended: true, revision: 2, reportId: 'demo-r-cbc'),
    RecordItem(id: 'demo-r-xray', kind: RecordKind.imaging, title: 'أشعة على الصدر', provider: 'مركز فيكتيفا للأشعة · 3 أكتوبر', date: _d(10, 3), reportId: 'demo-r-xray'),
  ];

  static ReportDetail report(String id) {
    final amended = id == 'demo-r-cbc';
    return ReportDetail(
      id: id,
      title: amended ? 'صورة دم كاملة' : (id == 'demo-r-xray' ? 'أشعة على الصدر' : 'صورة دهون الدم'),
      provider: amended ? 'معمل فيكتيفا' : 'معمل فيكتيفا',
      branch: 'فرع المعادي',
      released: _d(11, 28),
      revision: amended ? 2 : 1,
      amendReason: amended ? 'تصحيح وحدة القياس.' : null,
      amendedAt: amended ? _d(11, 3) : null,
      analytes: const [
        Analyte(name: 'المؤشر أ', value: '5.8', unit: 'mmol/L', low: 3.0, high: 7.0),
        Analyte(name: 'المؤشر ب', value: '1.9', unit: 'mmol/L', low: 1.0, high: 1.8, flag: 'H'),
        Analyte(name: 'المؤشر ج', value: '0.7', unit: 'g/L', low: 0.4, high: 1.2),
      ],
      documents: const [ReportDoc(id: 'demo-doc-1', name: 'Lab report (PDF)', mime: 'application/pdf', size: 245760)],
    );
  }

  static const note = NoteDetail(
    title: 'متابعة عيادة القلب', doctor: 'د. منى صالح', provider: 'مستشفى فيكتيفا',
    signed: null, released: null,
    body: 'نص الملاحظة كما وقّعها الطبيب وأتاحها لك. يُعرض هنا بخط المريض وبالمسافات الكاملة بين الأسطر.',
  );
}
