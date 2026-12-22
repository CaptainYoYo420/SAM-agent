import React, { useState, useEffect } from 'react'
import ReactDOM from 'react-dom/client'
import App from './App'
import LabWorkbench from './components/LabWorkbench'
import LiquidSmokeOverlay from './components/LiquidSmokeOverlay'
import SamAutomationsPage from './components/automations/SamAutomationsPage'
import StandaloneRunnerPage from './components/automations/StandaloneRunnerPage'
import LiveNotepadWindow from './components/LiveNotepadWindow'
import './index.css'

window.addEventListener('error', (e) => {
  console.error('[UNCAUGHT ERROR]', e.message, e.filename, e.lineno, e.colno, e.error?.stack)
})
window.addEventListener('unhandledrejection', (e) => {
  console.error('[UNHANDLED REJECTION]', e.reason?.stack || e.reason)
})

function Root() {
  const [route, setRoute] = useState(window.location.hash)

  useEffect(() => {
    const handleHashChange = () => setRoute(window.location.hash)
    window.addEventListener('hashchange', handleHashChange)
    return () => window.removeEventListener('hashchange', handleHashChange)
  }, [])

  if (route.startsWith('#/overlay')) {
    return <LiquidSmokeOverlay />
  }

  if (route.startsWith('#/lab')) {
    return <LabWorkbench />
  }

  if (route.startsWith('#/automations')) {
    return <SamAutomationsPage />
  }

  if (route.startsWith('#/runner')) {
    return <StandaloneRunnerPage />
  }

  if (route.startsWith('#/notepad')) {
    return <LiveNotepadWindow />
  }

  return <App />
}

ReactDOM.createRoot(document.getElementById('root')!).render(
  <React.StrictMode>
    <Root />
  </React.StrictMode>
)
