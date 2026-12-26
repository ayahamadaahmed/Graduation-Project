import { lazy } from 'react'
import { Routes, Route } from 'react-router-dom'
import NotFound from './pages/public/NotFound'
import PortalLayout from './layouts/PortalLayout'
import Home from './pages/public/Home'
import { Login, Register } from './pages/auth/Auth'

// Phase 4: route-level code splitting. The public pages and the portal shell load at once; each portal's
// screens are fetched the first time one of them is opened (one chunk per page module, shared by its routes).
// PortalLayout shows a quiet loading state in place of the page while a chunk loads, and a failed load is
// caught by the page-level error boundary, so the shell and navigation stay usable.
const page = (load, name) => lazy(() => load().then(m => ({ default: m[name] })))
const patientPages = () => import('./pages/patient/PatientPages')
const findCarePages = () => import('./pages/patient/FindCarePages')
const recordPages = () => import('./pages/patient/RecordPages')
const preparePage = () => import('./pages/patient/PreparePage')
const providerPages = () => import('./pages/provider/ProviderPages')
const prepSettingsPage = () => import('./pages/provider/PreparationSettings')
const doctorPages = () => import('./pages/doctor/DoctorPages')
const schedulePage = () => import('./pages/doctor/SchedulePage')
const staffReport = () => import('./pages/doctor/StaffReport')
const doctorAiReports = () => import('./pages/doctor/DoctorAIReports')
const receptionPages = () => import('./pages/receptionist/ReceptionPages')
const labPages = () => import('./pages/laboratory/LabPages')
const adminPages = () => import('./pages/admin/AdminPages')
const teleconsultPages = () => import('./pages/teleconsult/TeleconsultPages')
const analyticsPages = () => import('./pages/analytics/AnalyticsPages')

// Phase 4: when a session is already stored, start loading that role's main pages module at start-up, in
// parallel with the shell, instead of waiting for the route to render (removes one step from the load waterfall).
const HOME_MODULE = { patient: patientPages, doctor: doctorPages, reception: receptionPages, lab: labPages, provider: providerPages, admin: adminPages }
try {
  const role = JSON.parse(localStorage.getItem('medmind-demo-v5') || '{}')?.user?.roleKey
  if (HOME_MODULE[role]) HOME_MODULE[role]().catch(() => {})
} catch (e) { /* storage unavailable: the route loads the module as usual */ }

const PDash = page(patientPages, 'PDash')
const Appointments = page(patientPages, 'Appointments')
const Assistant = page(patientPages, 'Assistant')
const Messages = page(patientPages, 'Messages')
const FindCare = page(findCarePages, 'FindCare')
const ProviderDetails = page(findCarePages, 'ProviderDetails')
const Book = page(findCarePages, 'Book')
const Record = page(recordPages, 'Record')
const Reports = page(recordPages, 'Reports')
const ReportDetail = page(recordPages, 'ReportDetail')
const PreparePage = page(preparePage, 'default')
const ProvDash = page(providerPages, 'ProvDash')
const ProvAppts = page(providerPages, 'ProvAppts')
const ProvPatients = page(providerPages, 'ProvPatients')
const ProvPatient = page(providerPages, 'ProvPatient')
const ProvDoctors = page(providerPages, 'ProvDoctors')
const ProvBranches = page(providerPages, 'ProvBranches')
const ProvReports = page(providerPages, 'ProvReports')
const PreparationSettings = page(prepSettingsPage, 'default')
const DocDash = page(doctorPages, 'DocDash')
const DocPatients = page(doctorPages, 'DocPatients')
const DocChart = page(doctorPages, 'DocChart')
const Schedule = page(schedulePage, 'default')
const StaffReport = page(staffReport, 'default')
const DoctorAIReportsList = page(doctorAiReports, 'DoctorAIReportsList')
const DoctorAIReportDetail = page(doctorAiReports, 'DoctorAIReportDetail')
const Reception = page(receptionPages, 'Reception')
const Requests = page(receptionPages, 'Requests')
const Escalations = page(receptionPages, 'Escalations')
const LabDash = page(labPages, 'LabDash')
const LabQueue = page(labPages, 'LabQueue')
const LabReview = page(labPages, 'LabReview')
const LabBookings = page(labPages, 'LabBookings')
const LabResultEntry = page(labPages, 'LabResultEntry')
const AdminOv = page(adminPages, 'AdminOv')
const AdminProviders = page(adminPages, 'AdminProviders')
const AdminProviderNew = page(adminPages, 'AdminProviderNew')
const AdminOrg = page(adminPages, 'AdminOrg')
const AdminUsers = page(adminPages, 'AdminUsers')
const AdminRoles = page(adminPages, 'AdminRoles')
const AdminAudit = page(adminPages, 'AdminAudit')
const TeleconsultHub = page(teleconsultPages, 'TeleconsultHub')
const TeleconsultRoom = page(teleconsultPages, 'TeleconsultRoom')
const PlatformAnalytics = page(analyticsPages, 'PlatformAnalytics')
const ProviderAnalytics = page(analyticsPages, 'ProviderAnalytics')
const DoctorAnalytics = page(analyticsPages, 'DoctorAnalytics')

export default function App() {
  return (
    <Routes>
      {/* Public Pages */}
      <Route path="/" element={<Home />} />
      <Route path="/login" element={<Login />} />
      <Route path="/register" element={<Register />} />

      {/* Patient Portal */}
      <Route path="/patient" element={<PortalLayout portal="patient" />}>
        <Route index element={<PDash />} />
        <Route path="find-care" element={<FindCare />} />
        <Route path="providers/:id" element={<ProviderDetails />} />
        <Route path="book" element={<Book />} />
        <Route path="appointments" element={<Appointments />} />
        <Route path="prepare/:id" element={<PreparePage />} />
        <Route path="teleconsult" element={<TeleconsultHub role="patient" />} />
        <Route path="teleconsult/room/:id" element={<TeleconsultRoom role="patient" />} />
        <Route path="record" element={<Record />} />
        <Route path="reports" element={<Reports />} />
        <Route path="reports/:id" element={<ReportDetail />} />
        <Route path="assistant" element={<Assistant />} />
        <Route path="messages" element={<Messages />} />
      </Route>

      {/* Provider Administrator Portal */}
      <Route path="/provider" element={<PortalLayout portal="provider" />}>
        <Route index element={<ProvDash />} />
        <Route path="appointments" element={<ProvAppts />} />
        <Route path="patients" element={<ProvPatients />} />
        <Route path="patients/:id" element={<ProvPatient />} />
        <Route path="patients/:id/reports/:rid" element={<StaffReport role="provider" />} />
        <Route path="doctors" element={<ProvDoctors />} />
        <Route path="branches" element={<ProvBranches />} />
        <Route path="preparation" element={<PreparationSettings />} />
        <Route path="reports" element={<ProvReports />} />
        <Route path="analytics" element={<ProviderAnalytics />} />
      </Route>

      {/* Doctor Portal */}
      <Route path="/doctor" element={<PortalLayout portal="doctor" />}>
        <Route index element={<DocDash />} />
        <Route path="schedule" element={<Schedule />} />
        <Route path="patients" element={<DocPatients />} />
        <Route path="patients/:id" element={<DocChart />} />
        <Route path="patients/:id/reports/:rid" element={<StaffReport role="doctor" />} />
        <Route path="teleconsult" element={<TeleconsultHub role="doctor" />} />
        <Route path="teleconsult/room/:id" element={<TeleconsultRoom role="doctor" />} />
        <Route path="ai-reports" element={<DoctorAIReportsList />} />
        <Route path="ai-reports/:id" element={<DoctorAIReportDetail />} />
        <Route path="analytics" element={<DoctorAnalytics />} />
      </Route>

      {/* Receptionist Portal */}
      <Route path="/reception" element={<PortalLayout portal="reception" />}>
        {/* Check-in happens on the desk page itself; there is no separate alias route. */}
        <Route index element={<Reception />} />
        <Route path="requests" element={<Requests />} />
        <Route path="escalations" element={<Escalations />} />
      </Route>

      {/* Laboratory Staff Portal */}
      <Route path="/lab" element={<PortalLayout portal="lab" />}>
        <Route index element={<LabDash />} />
        <Route path="bookings" element={<LabBookings />} />
        <Route path="bookings/:id/results" element={<LabResultEntry />} />
        <Route path="queue" element={<LabQueue />} />
        <Route path="review/:id" element={<LabReview />} />
        {/* Result upload is part of the queue page; there is no separate alias route. */}
      </Route>

      {/* Platform Administrator Portal */}
      <Route path="/admin" element={<PortalLayout portal="admin" />}>
        <Route index element={<AdminOv />} />
        <Route path="providers" element={<AdminProviders />} />
        <Route path="providers/new" element={<AdminProviderNew />} />
        <Route path="providers/:id" element={<AdminOrg />} />
        <Route path="users" element={<AdminUsers />} />
        <Route path="roles" element={<AdminRoles />} />
        <Route path="analytics" element={<PlatformAnalytics />} />
        <Route path="audit" element={<AdminAudit />} />
      </Route>

      {/* 404 Fallback */}
      <Route path="*" element={<NotFound />} />
    </Routes>
  )
}
