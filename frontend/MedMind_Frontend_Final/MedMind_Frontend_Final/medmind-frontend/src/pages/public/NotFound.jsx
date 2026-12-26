import { Link } from 'react-router-dom'
import { Compass } from 'lucide-react'
import { useDemo } from '../../context/DemoContext'
import { Btn, Wordmark } from '../../components/common/ui'

// 404 — empty-state pattern (board F5): explains the absence and offers one recovery action.
export default function NotFound() {
  const { user, lang } = useDemo()
  const ar = lang === 'ar'
  const home = user ? '/' + user.roleKey : '/'
  return (
    <div className="auth" style={{ flexDirection: 'column', alignItems: 'center', padding: '32px 16px' }}>
      <Link to="/" style={{ textDecoration: 'none', alignSelf: 'center' }}><Wordmark /></Link>
      <div className="empty" style={{ margin: 'auto', maxWidth: 520 }}>
        <span className="ei" aria-hidden="true"><Compass size={30} /></span>
        <p className="eyebrow">404</p>
        <h1 style={{ fontSize: 26 }}>{ar ? 'لم نجد هذه الصفحة' : 'We couldn’t find this page'}</h1>
        <p>{ar ? 'ربما تغيّر الرابط أو أن الصفحة غير موجودة.' : 'The link may have changed, or the page doesn’t exist.'}</p>
        <Btn to={home}>{user ? (ar ? 'العودة إلى مساحة عملي' : 'Back to my workspace') : (ar ? 'العودة إلى الرئيسية' : 'Back to MedMind home')}</Btn>
      </div>
    </div>
  )
}
