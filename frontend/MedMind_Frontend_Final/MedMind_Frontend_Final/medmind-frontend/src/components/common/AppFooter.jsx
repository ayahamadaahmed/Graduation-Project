import { Link } from 'react-router-dom'
import { ShieldCheck, Heart, Sparkles, MapPin, Mail, Phone, ExternalLink } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Wordmark } from './ui'

export default function AppFooter() {
  const { lang, user } = useDemo()
  const isAr = lang === 'ar'

  return (
    <footer className="app-footer" role="contentinfo">
      <div className="footer-inner">
        {/* Brand & Description */}
        <div className="footer-brand">
          <div className="footer-logo">
            <Wordmark onDark />
          </div>
          <p className="footer-tagline">
            {isAr
              ? 'المنصة الذكية المتكاملة لمشاركة الرعاية الصحية وإدارة السجلات السريرية في مصر.'
              : 'AI-Powered Healthcare Engagement & Clinical Documentation Platform.'}
          </p>
          <div className="footer-badges">
            <span className="badge">
              <ShieldCheck size={13} />
              <span>{isAr ? 'سجلات مقيدة بالصلاحيات' : 'Role-Scoped Health Records'}</span>
            </span>
            <span className="badge">
              <Sparkles size={13} />
              <span>{isAr ? 'نموذج أولي · بيانات نموذجية' : 'Prototype · sample data'}</span>
            </span>
          </div>
        </div>

        {/* Column 1: Quick Navigation */}
        <div className="footer-col">
          <h4>{isAr ? 'روابط سريعة' : 'Quick Links'}</h4>
          <ul>
            <li>
              <Link to="/patient/find-care">{isAr ? 'دليل المستشفيات والعيادات' : 'Find Healthcare Providers'}</Link>
            </li>
            <li>
              <Link to="/patient/book">{isAr ? 'حجز موعد (13 مرحلة)' : 'Book an Appointment'}</Link>
            </li>
            <li>
              <Link to="/patient/teleconsult">{isAr ? 'العيادة الافتراضية والاستشارات' : 'Virtual Teleconsultations'}</Link>
            </li>
            <li>
              <Link to="/login">{isAr ? 'تسجيل الدخول وبوابات العمل' : 'Portal Sign In'}</Link>
            </li>
          </ul>
        </div>

        {/* Column 2: Clinical Services */}
        <div className="footer-col">
          <h4>{isAr ? 'الخدمات السريرية' : 'Clinical Services'}</h4>
          <ul>
            <li>
              <Link to="/patient/record">{isAr ? 'السجل الطبي الموحد (EHR)' : 'Electronic Health Records'}</Link>
            </li>
            <li>
              <Link to="/patient/reports">{isAr ? 'التقارير المخبرية والتشخيصية' : 'Diagnostic Lab Reports'}</Link>
            </li>
            <li>
              <Link to="/patient/assistant">{isAr ? 'المساعد الطبي الذكي (ثنائي اللغة)' : 'AI Healthcare Assistant'}</Link>
            </li>
            {user?.roleKey === 'doctor' && (
              <li>
                <Link to="/doctor/ai-reports">{isAr ? 'مراجعة واعتماد تقارير SOAP' : 'SOAP Note Review Workbench'}</Link>
              </li>
            )}
          </ul>
        </div>

        {/* Column 3: Governance & Compliance */}
        <div className="footer-col">
          <h4>{isAr ? 'الحوكمة والأمان' : 'Governance & Policy'}</h4>
          <ul>
            <li>
              <span style={{ color: 'var(--text-on-dark-secondary)', fontSize: 13, display: 'inline-block', lineHeight: 1.6 }}>
                {isAr
                  ? 'نموذج أولي: لم يتم تقييم الامتثال التنظيمي أو حماية البيانات بعد.'
                  : 'Prototype: regulatory and data-protection compliance has not been assessed.'}
              </span>
            </li>
            <li>
              <span style={{ color: 'var(--text-on-dark-secondary)', fontSize: 13, display: 'inline-block', marginTop: 4 }}>
                {isAr ? 'النصوص القانونية ونصوص الخصوصية قيد المراجعة.' : 'Legal and privacy texts are pending review.'}
              </span>
            </li>
            <li style={{ marginTop: 8 }}>
              <div style={{ display: 'flex', alignItems: 'center', gap: 6, color: 'var(--text-on-dark-secondary)', fontSize: 12 }}>
                <MapPin size={14} color="var(--teal)" />
                <span>{isAr ? 'القاهرة والجيزة، مصر' : 'Cairo & Giza, Egypt'}</span>
              </div>
            </li>
          </ul>
        </div>
      </div>

      {/* Bottom Bar */}
      <div className="footer-bottom">
        <div className="footer-bottom-inner">
          <p className="footer-copy">
            &copy; {new Date().getFullYear()} MedMind. {isAr ? 'جميع الحقوق محفوظة.' : 'All Rights Reserved.'}
          </p>
          <p>{isAr ? 'الشروط وإشعار الخصوصية بانتظار المراجعة القانونية.' : 'Terms and privacy notice are pending legal review.'}</p>
        </div>
      </div>
    </footer>
  )
}
