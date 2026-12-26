import { Link } from 'react-router-dom'
import { Table, Badge } from './ui'
import { providers, doctors, byId } from '../../data/mockProviders'
import { patients } from '../../data/mockPatients'
import { fmtDate, fmt12 } from '../../utils/format'
import { useDemo } from '../../context/DemoContext'
import { visitLabel, specialtyLabel } from '../../utils/labels'
import { statusText } from '../patient/ApptCards'

// Shared appointment table (patient, provider, doctor and reception views all read the same demo state).
// Worklist pattern: date/time in Mono, doctor with specialty underneath, status chip (icon + word).
// The provider column is shown only when the rows span more than one provider.
export default function ApptTable({ rows, actions, showPatient, profileBase, empty = 'No appointments', emptyAction }) {
  const ar = useDemo().lang === 'ar'
  const L = (en, a) => (ar ? a : en)
  const multiProvider = new Set(rows.map(a => a.providerId)).size > 1 || !showPatient
  const name = a => byId(patients, a.patientId)?.name || a.patientName
  const cols = [
    ...(showPatient
      ? [{
          h: L('Patient', 'المريض'),
          render: a => (
            <span style={{ display: 'grid' }}>
              {profileBase ? <Link className="pl" to={profileBase + a.patientId}>{name(a)}</Link> : <b>{name(a)}</b>}
              <span className="mu mono"><bdi>{a.patientId}</bdi></span>
            </span>
          )
        }]
      : []),
    ...(multiProvider
      ? [{
          h: L('Provider', 'مقدم الخدمة'),
          render: a => (
            <span style={{ display: 'grid' }}>
              <span>{byId(providers, a.providerId)?.name}</span>
              {a.branch && <span className="mu">{a.branch}</span>}
            </span>
          )
        }]
      : []),
    {
      h: L('Doctor', 'الطبيب'),
      render: a => {
        const d = byId(doctors, a.doctorId)
        return (
          <span style={{ display: 'grid' }}>
            <span>{d?.name}</span>
            <span className="mu">{specialtyLabel(d?.specialty, ar)}</span>
          </span>
        )
      }
    },
    {
      h: L('Date & time', 'التاريخ والوقت'),
      render: a => (
        <span style={{ display: 'grid', whiteSpace: 'nowrap' }} className="tn">
          <span className="mono" style={{ fontSize: 14 }}><bdi>{fmtDate(a.date)}</bdi></span>
          <span className="mu mono"><bdi>{fmt12(a.time)}</bdi></span>
        </span>
      )
    },
    { h: L('Visit', 'الزيارة'), render: a => <Badge className="type">{visitLabel(a.visit, ar)}</Badge> },
    { h: L('Status', 'الحالة'), render: a => <Badge>{ar ? statusText(a.status, true) : a.status}</Badge> },
    ...(actions ? [{ h: L('Actions', 'الإجراءات'), render: actions }] : [])
  ]
  return (
    <Table
      cols={cols}
      rows={[...rows].sort((a, b) => (a.date + a.time).localeCompare(b.date + b.time))}
      empty={empty}
      emptyAction={emptyAction}
    />
  )
}
