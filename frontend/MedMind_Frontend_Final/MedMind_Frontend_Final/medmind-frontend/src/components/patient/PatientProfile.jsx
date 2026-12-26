import { useState } from 'react'
import { Link } from 'react-router-dom'
import {
  FileText, Activity, ShieldCheck, Heart, AlertCircle, Sparkles,
  Calendar, Stethoscope, Clock, CheckCircle2, Lock
} from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { patients } from '../../data/mockPatients'
import { providers, doctors, byId } from '../../data/mockProviders'
import { Tabs, Table, Badge, Notice, Btn } from '../common/ui'
import ApptTable from '../common/ApptTable'
import { visibleReports, visibleNotes } from '../../utils/record'
import { originOf, ORIGIN, patientStatusLabel, noteReleased } from '../../services/recordAccess'
import { fmtDate } from '../../utils/format'
import { age } from '../../utils/slots'
import { reportCat, visitLabel, reportStatusLabel } from '../../utils/labels'

const TAB_AR = {"Overview": "نظرة عامة", "Medical History": "التاريخ الطبي", "Allergies": "الحساسية", "Medications": "الأدوية", "Appointments & Encounters": "المواعيد والزيارات", "Clinical Notes": "الملاحظات السريرية", "Laboratory Reports": "تقارير المعمل", "Radiology & Imaging": "الأشعة والتصوير", "AI Clinical Notes (SOAP)": "ملاحظات الاستشارة (SOAP)"}

const TABS = [
  'Overview',
  'Medical History',
  'Allergies',
  'Medications',
  'Appointments & Encounters',
  'Clinical Notes',
  'Laboratory Reports',
  'Radiology & Imaging',
  'AI Clinical Notes (SOAP)'
]

export default function PatientProfile({ patientId, viewer = 'staff', reportTo, canReview }) {
  const s = useDemo()
  const p = byId(patients, patientId)
  const [tab, setTab] = useState('Overview')
  const ar = s.lang === 'ar'
  const L = (en, a) => (ar ? a : en)

  // No fallback patient: showing someone else's record is worse than showing nothing.
  if (!p) {
    return (
      <div className="card" style={{ textAlign: 'center' }}>
        <Notice type="err">{L('No patient record is linked to this session.', 'لا يوجد سجل مريض مرتبط بهذه الجلسة.')}</Notice>
      </div>
    )
  }

  // One visibility rule (services/recordAccess). Patient: released results, released notes, own uploads.
  // Staff (doctor): what the signed-in doctor may open — care relationship required, never unreleased results.
  const patientView = viewer === 'patient'
  const all = visibleReports(s, patientId, viewer, s.actor)
  const reps = all.filter(r => originOf(r) !== ORIGIN.AI)
  const notes = visibleNotes(s, patientId, viewer, s.actor)
  const statusText = r => (patientView ? patientStatusLabel(r, ar) : r.status === 'Approved' ? (r.release?.status === 'released' ? L('Approved · released', 'معتمد · صادر') : L('Approved · not released', 'معتمد · لم يصدر')) : reportStatusLabel(r.status, ar))

  // Timeline built from this patient's own records, newest first (no hardcoded dates).
  const timeline = [
    ...all.map(r => ({
      date: r.date,
      title: r.name,
      sub: `${statusText(r)} · ${byId(providers, r.providerId)?.name || (r.source === 'patient' ? L('Patient upload', 'ملف رفعه المريض') : L('Care facility', 'منشأة رعاية'))}`
    })),
    ...s.appointments
      .filter(a => a.patientId === patientId && a.status === 'Completed')
      .map(a => ({
        date: a.date,
        title: ar ? `زيارة ${visitLabel(a.visit, ar)} مع ${byId(doctors, a.doctorId)?.name || 'الطبيب'}` : `${a.visit} visit with ${byId(doctors, a.doctorId)?.name || 'clinician'}`,
        sub: `${a.encounter} · ${byId(providers, a.providerId)?.name || L('Care facility', 'منشأة رعاية')}`
      })),
    ...(p.history || []).map(h => ({ date: h.date, title: L('Care history updated', 'تحديث في التاريخ المرضي'), sub: h.text }))
  ]
    .sort((a, b) => b.date.localeCompare(a.date))
    .slice(0, 5)

  // AI documentation notes (SOAP notes)
  const aiReports = all.filter(r => originOf(r) === ORIGIN.AI)

  const list = items => (
    <div style={{ display: 'grid', gap: 8 }}>
      {items && items.length ? (
        items.map((v, i) => (
          <div key={i} className="card" style={{ padding: '12px 16px', display: 'flex', alignItems: 'center', gap: 10 }}>
            <div style={{ width: 8, height: 8, borderRadius: '50%', background: 'var(--teal)' }} />
            <b style={{ fontSize: 14 }}>{v}</b>
          </div>
        ))
      ) : (
        <Notice>{L('Nothing recorded in this section.', 'لا يوجد شيء مسجل في هذا القسم.')}</Notice>
      )}
    </div>
  )

  const R = type => {
    const list = reps.filter(r =>
      type === 'Other'
        ? !['Laboratory', 'Radiology', 'Consultation Note'].includes(r.type)
        : r.type === type
    )
    return (
      <Table
        rows={list}
        empty={L('No records available in this section.', 'لا توجد سجلات في هذا القسم.')}
        cols={[
          {
            h: L('Report', 'التقرير'),
            render: r =>
              reportTo ? (
                <Link className="pl" to={reportTo(r)}>{r.name}</Link>
              ) : (
                <b>{r.name}</b>
              )
          },
          {
            h: L('Source', 'المصدر'),
            render: r => (r.source === 'patient' ? L('Patient upload (not verified)', 'ملف رفعه المريض (غير متحقق منه)') : L('Issued by the facility', 'صادر عن المنشأة'))
          },
          {
            h: L('Healthcare provider', 'مقدم الخدمة'),
            render: r => byId(providers, r.providerId)?.name || (r.source === 'patient' ? L('Not shared with a provider', 'لم يُشارك مع مقدم خدمة') : '—')
          },
          { h: L('Date', 'التاريخ'), render: r => fmtDate(r.date) },
          {
            h: L('Status', 'الحالة'),
            render: r => {
              const cls = r.source === 'patient' ? (r.status === 'Reviewed' ? 'badge navy' : 'badge warn') : 'badge success'
              return <span className={cls}>{statusText(r)}</span>
            }
          },
          ...(reportTo
            ? [
                {
                  h: L('Action', 'الإجراء'),
                  render: r => (
                    <Link className="btn o" to={reportTo(r)}>
                      {canReview && r.source === 'patient' ? L('Review report', 'مراجعة التقرير') : L('View details', 'عرض التفاصيل')}
                    </Link>
                  )
                }
              ]
            : [])
        ]}
      />
    )
  }

  return (
    <div style={{ display: 'grid', gap: 18 }}>
      {/* Patient Header Card matching mockup in media_1794634425037_657aa7de.jpg */}
      <div className="card" style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: 16 }}>
        <div style={{ display: 'flex', alignItems: 'center', gap: 16 }}>
          <div className="av">
            {p.name.split(' ').map(x => x[0]).join('').slice(0, 2)}
          </div>
          <div>
            <div style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
              <h2 style={{ fontSize: 20 }}>{p.name}</h2>
              <span className="badge locked">{L('Private record', 'سجل خاص')}</span>
            </div>
            <p className="mu" style={{ marginTop: 4 }}>
              <span className="mono"><bdi>{p.id}</bdi></span> · {L('Born', 'تاريخ الميلاد')} <bdi>{fmtDate(p.dob)}</bdi> ({L('age', 'العمر')} <bdi className="tn">{age(p.dob)}</bdi>) · {L('Blood group', 'فصيلة الدم')} <bdi>{p.bloodType || L('not recorded', 'غير مسجلة')}</bdi>
            </p>
            <p className="mu" style={{ marginTop: 2 }}>
              {L('National ID', 'الرقم القومي')} <span className="mono"><bdi>{p.nationalId || '—'}</bdi></span>
            </p>
          </div>
        </div>

        <div className="row">
          <span className="badge type">
            <ShieldCheck size={14} aria-hidden="true" />
            <span>{L('Shown with your role’s permissions', 'معروض وفق صلاحيات دورك')}</span>
          </span>
        </div>
      </div>

      {/* Navigation Tabs */}
      <Tabs label={L('Record sections', 'أقسام السجل')} tabs={TABS.map(t => ({ id: t, label: ar ? TAB_AR[t] : t }))} value={tab} onChange={setTab} />

      {/* TAB 1: Overview (Exact Match with UI Mockup in image) */}
      {tab === 'Overview' && (
        <div style={{ display: 'grid', gap: 20 }}>
          {/* 4 Summary Metric Cards from Mockup */}
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(200px, 1fr))' }}>
            {[
              [L('Conditions', 'الحالات المرضية'), p.conditions?.length || 0, L('active', 'نشطة'), p.conditions?.join(', ') || L('None recorded', 'لا شيء مسجل')],
              [L('Allergies', 'الحساسية'), p.allergies?.length || 0, L('recorded', 'مسجلة'), p.allergies?.join(', ') || L('None recorded', 'لا شيء مسجل')],
              [L('Medications', 'الأدوية'), p.medications?.length || 0, L('listed', 'مدرجة'), L('Current prescriptions', 'الوصفات الحالية')],
              [L('Reports', 'التقارير'), all.length, L('available', 'متاحة'), patientView ? L('Released to you, and your uploads', 'الصادرة لك وملفاتك المرفوعة') : L('Those your role may open', 'ما يسمح دورك بفتحه')]
            ].map(([label, n, word, sub]) => (
              <div key={label} className="card" style={{ display: 'grid', gap: 4 }}>
                <span className="mu" style={{ fontWeight: 500 }}>{label}</span>
                <span style={{ display: 'flex', alignItems: 'baseline', gap: 8 }}>
                  <b className="tn" style={{ font: '600 32px/40px var(--font-display)' }}>{n}</b>
                  <span className="mu">{word}</span>
                </span>
                <span className="helper">{sub}</span>
              </div>
            ))}
          </div>

          {/* Two-Column Grid: Timeline on Left, Recent Reports on Right */}
          <div className="grid" style={{ gridTemplateColumns: 'repeat(auto-fit, minmax(min(100%, 320px), 1fr))', gap: 20 }}>
            {/* Medical History Timeline from Mockup */}
            <div className="card" style={{ display: 'grid', gap: 14 }}>
              <h3 style={{ fontSize: 17 }}>{L('Medical history timeline', 'الخط الزمني للتاريخ الطبي')}</h3>
              <p className="mu" style={{ fontSize: 12 }}>{L('Previous visits and recorded conditions', 'الزيارات السابقة والحالات المسجلة')}</p>

              <div style={{ display: 'grid', gap: 12, marginTop: 4 }}>
                {timeline.length ? (
                  timeline.map((t, i) => (
                    <div key={t.date + t.title} style={{ display: 'flex', gap: 12, alignItems: 'flex-start' }}>
                      <div
                        style={{
                          width: 10,
                          height: 10,
                          borderRadius: '50%',
                          background: i === 0 ? 'var(--forest-700)' : 'var(--forest-300)',
                          marginTop: 5,
                          flex: 'none'
                        }}
                      />
                      <div>
                        <div style={{ fontWeight: 700, fontSize: 14 }}>
                          <bdi>{fmtDate(t.date)}</bdi> · {t.title}
                        </div>
                        <div className="mu" style={{ fontSize: 12 }}>{t.sub}</div>
                      </div>
                    </div>
                  ))
                ) : (
                  <Notice>{L('No visits, reports or history recorded for this patient yet.', 'لا توجد زيارات أو تقارير أو تاريخ مسجل لهذا المريض بعد.')}</Notice>
                )}
              </div>
            </div>

            {/* Recent Reports List from Mockup */}
            <div className="card" style={{ display: 'grid', gap: 14 }}>
              <h3 style={{ fontSize: 17 }}>{L('Recent reports', 'أحدث التقارير')}</h3>
              <p className="mu" style={{ fontSize: 12 }}>{L('Every record carries its date', 'كل سجل يحمل تاريخه')}</p>

              <div style={{ display: 'grid', gap: 10 }}>
                {all.slice(0, 4).map(r => (
                  <div
                    key={r.id}
                    style={{
                      border: '1px solid var(--line)',
                      borderRadius: 8,
                      padding: 12,
                      display: 'flex',
                      justifyContent: 'space-between',
                      alignItems: 'center'
                    }}
                  >
                    <div>
                      <div style={{ fontWeight: 700, fontSize: 13 }}>{r.name}</div>
                      <div className="mu" style={{ fontSize: 11 }}><bdi>{fmtDate(r.date)}</bdi> · {reportCat(r.category, ar)}</div>
                    </div>
                    <span className="badge success" style={{ fontSize: 11 }}>{statusText(r)}</span>
                  </div>
                ))}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: Medical History */}
      {tab === 'Medical History' && (
        <Table
          rows={p.history.map((h, i) => ({ ...h, id: i }))}
          cols={[
            { h: L('Date', 'التاريخ'), render: h => fmtDate(h.date) },
            { h: L('Documented clinical event', 'الحدث السريري الموثق'), k: 'text' }
          ]}
        />
      )}

      {/* TAB 3: Allergies */}
      {tab === 'Allergies' && (
        <div>
          <div className="notice warn" style={{ marginBottom: 14 }}>
            {L('Allergies as recorded in this demo. MedMind does not check prescriptions against them — always confirm allergies with the patient.', 'الحساسية كما سُجلت في هذا العرض. لا يقارن MedMind الوصفات بها — تأكد دائمًا من الحساسية مع المريض.')}
          </div>
          {list(p.allergies)}
        </div>
      )}

      {/* TAB 4: Medications */}
      {tab === 'Medications' && list(p.medications)}

      {/* TAB 5: Appointments & Encounters */}
      {tab === 'Appointments & Encounters' && (
        <ApptTable
          rows={s.appointments.filter(a => a.patientId === patientId)}
          empty={L('No recorded appointments for this patient.', 'لا توجد مواعيد مسجلة لهذا المريض.')}
        />
      )}

      {/* TAB 6: Clinical Notes */}
      {tab === 'Clinical Notes' && (
        notes.length ? (
          <Table
            rows={notes}
            cols={[
              { h: L('Date', 'التاريخ'), render: n => fmtDate(n.date) },
              { h: L('Encounter', 'الزيارة'), k: 'encounter' },
              { h: L('Attending doctor', 'الطبيب المعالج'), render: n => byId(doctors, n.doctorId)?.name || L('Physician', 'الطبيب') },
              { h: L('Chief complaint', 'الشكوى الرئيسية'), k: 'reason' },
              { h: L('Assessment', 'التقييم'), k: 'assessment' },
              { h: L('Plan', 'الخطة'), k: 'plan' },
              ...(patientView ? [] : [{ h: L('Shared with patient', 'مُشارك مع المريض'), render: n => <span className={noteReleased(n) ? 'badge success' : 'badge warn'}>{noteReleased(n) ? L('Released', 'صادر') : L('Not released', 'لم يصدر')}</span> }])
            ]}
          />
        ) : (
          <Notice>{patientView ? L('No clinical notes have been shared with you yet. Your doctor releases them after the visit.', 'لم تُشارك معك ملاحظات سريرية بعد. يصدرها طبيبك بعد الزيارة.') : L('No physician clinical notes recorded yet.', 'لا توجد ملاحظات سريرية مسجلة بعد.')}</Notice>
        )
      )}

      {/* TAB 7: Laboratory Reports */}
      {tab === 'Laboratory Reports' && R('Laboratory')}

      {/* TAB 8: Radiology & Imaging */}
      {tab === 'Radiology & Imaging' && R('Radiology')}

      {/* TAB 9: AI Clinical Notes (SOAP Notes) */}
      {tab === 'AI Clinical Notes (SOAP)' && (
        <div style={{ display: 'grid', gap: 16 }}>
          <div className="notice ai" style={{ display: 'flex', alignItems: 'center', gap: 10 }}>
            <Sparkles size={18} color="#A24C26" />
            <span>
              {patientView
                ? L('Only consultation notes your doctor signed and then released to you.', 'ملاحظات الاستشارة التي وقّعها طبيبك ثم أصدرها لك فقط.')
                : L('Your own AI drafts in every state, and colleagues’ notes once they are signed. A signed note reaches the patient only after its doctor releases it.', 'مسوداتك بكل حالاتها، وملاحظات زملائك بعد توقيعها. لا تصل الملاحظة الموقعة إلى المريض إلا بعد أن يصدرها طبيبها.')}
            </span>
          </div>

          {aiReports.length ? (
            <div style={{ display: 'grid', gap: 14 }}>
              {aiReports.map(rep => (
                <div key={rep.id} className="card" style={{ display: 'grid', gap: 10, borderLeft: '4px solid #A24C26' }}>
                  <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                    <b>{rep.name}</b>
                    <span className={rep.status === 'Approved' ? 'badge success' : 'badge warn'}>
                      {statusText(rep)}
                    </span>
                  </div>
                  <div className="mu" style={{ fontSize: 12 }}>
                    {L('Encounter', 'الزيارة')}: <bdi className="mono">{rep.encounter}</bdi> · {L('Date', 'التاريخ')}: <bdi>{fmtDate(rep.date)}</bdi>{rep.confidenceScore ? ` · ${L('Confidence', 'الثقة')}: ${rep.confidenceScore}% (${L('illustrative', 'توضيحي')})` : ''}
                  </div>
                  {rep.soap && (
                    <div style={{ display: 'grid', gap: 6, fontSize: 13, background: '#FBF8F3', padding: 12, borderRadius: 8 }}>
                      <div><b>{L('Subjective', 'الشكوى')}:</b> {rep.soap.subjective}</div>
                      <div><b>{L('Assessment', 'التقييم')}:</b> {rep.soap.assessment}</div>
                      <div><b>{L('Plan', 'الخطة')}:</b> {rep.soap.plan}</div>
                    </div>
                  )}
                  {rep.doctorApproval && (
                    <div style={{ fontSize: 12, color: '#3C6B1F' }}>
                      ✓ {L('Approved by', 'اعتمده')} {rep.doctorApproval.approvedBy} · <bdi>{fmtDate(String(rep.doctorApproval.approvedAt).slice(0, 10))}</bdi> ({L('demo sign-off', 'توقيع تجريبي')})
                    </div>
                  )}
                  {reportTo && (
                    <div style={{ marginTop: 4 }}>
                      <Btn o to={reportTo(rep)}>{L('Open the full note', 'فتح الملاحظة كاملة')}</Btn>
                    </div>
                  )}
                </div>
              ))}
            </div>
          ) : (
            <Notice>{patientView ? L('No consultation notes have been released to you yet.', 'لم تصدر لك ملاحظات استشارة بعد.') : L('No AI clinical notes you can open.', 'لا توجد ملاحظات سريرية يمكنك فتحها.')}</Notice>
          )}
        </div>
      )}
    </div>
  )
}
