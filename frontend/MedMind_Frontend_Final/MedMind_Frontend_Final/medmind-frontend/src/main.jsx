import React from 'react'
import {createRoot} from 'react-dom/client'
import {BrowserRouter} from 'react-router-dom'
import {DemoProvider} from './context/DemoContext'
import {RouteErrorBoundary, CrashProbe} from './components/common/ErrorBoundary'
import App from './App'
import Splash from './components/common/Splash'
import './styles/fonts.css'
import './styles/global.css'
import './styles/evolved.css'
import './styles/refine.css'
// Splash (Phase 3B, WP-C): phone-only overlay outside the error boundary; the app renders beneath it at once.
// App-level error boundary (REC-01): an unexpected render error shows a recovery screen, never a blank page.
createRoot(document.getElementById('root')).render(<BrowserRouter><DemoProvider><Splash/><RouteErrorBoundary><CrashProbe scope="app"/><App/></RouteErrorBoundary></DemoProvider></BrowserRouter>)
