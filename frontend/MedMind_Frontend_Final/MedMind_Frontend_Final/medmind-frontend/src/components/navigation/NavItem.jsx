import { NavLink } from 'react-router-dom'
import {
  LayoutDashboard, LayoutGrid, Home, Search, CalendarDays, CalendarClock, FileText, ClipboardList,
  Bot, MessageCircle, Users, Clock, Building2, Building, Settings, FlaskConical,
  Stethoscope, ShieldCheck, ScrollText, TriangleAlert, Video,
  CalendarPlus, BarChart3, Sparkles, Activity, UserCheck, UploadCloud, TestTube
} from 'lucide-react'

export const ICONS = {
  LayoutDashboard, LayoutGrid, Home, Search, CalendarDays, CalendarClock, FileText, ClipboardList,
  Bot, MessageCircle, Users, Clock, Building2, Building, Settings, FlaskConical,
  Stethoscope, ShieldCheck, ScrollText, TriangleAlert, Video,
  CalendarPlus, BarChart3, Sparkles, Activity, UserCheck, UploadCloud, TestTube
}

// Sidebar / rail item. Icons: Lucide, 19 px, stroke 1.75 (2.0 when active), not mirrored in RTL.
// In the 72 px rail the label is visually hidden but stays the accessible name; `title` gives the tooltip.
export default function NavItem({ to, label, icon, end, onClick }) {
  const I = ICONS[icon] || LayoutDashboard
  return (
    <NavLink to={to} end={end} title={label} onClick={onClick}>
      {({ isActive }) => (
        <>
          <I size={19} strokeWidth={isActive ? 2 : 1.75} aria-hidden="true" focusable="false" />
          <span>{label}</span>
        </>
      )}
    </NavLink>
  )
}
