import { useEffect, useState } from 'react'
import { Link, useLocation } from 'react-router-dom'
import Sidebar from '../Sidebar/Sidebar'
import { useAuth } from '../../context/AuthContext'
import { checkBackendHealth } from '../../services/api'
import { IconMenu, IconUser } from '../Icons/Icons'
import './AppLayout.css'

const PAGE_LABELS = {
  '/dashboard': 'Dashboard',
  '/upload': 'Upload Lecture',
  '/videos': 'My Videos',
  '/chat': 'AI Chat Workspace',
  '/transcript': 'Transcript Explorer',
  '/settings': 'Settings',
}

export default function AppLayout({ children }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)
  const [systemStatus, setSystemStatus] = useState('checking')
  const { user } = useAuth()
  const location = useLocation()

  useEffect(() => {
    let active = true
    const probe = async () => {
      try {
        await checkBackendHealth()
        if (active) setSystemStatus('online')
      } catch {
        if (active) setSystemStatus('offline')
      }
    }
    probe()
    return () => {
      active = false
    }
  }, [location.pathname])

  const pageLabel = PAGE_LABELS[location.pathname] || 'Academic Workspace'
  const userLabel =
    user?.user_metadata?.full_name ||
    user?.email ||
    'Sign in (SSO)'

  return (
    <div className="app-shell">
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <div className="app-main">
        <header className="app-topbar">
          <div className="topbar-left">
            <button
              type="button"
              className="mobile-menu-btn"
              onClick={() => setSidebarOpen(true)}
              aria-label="Open navigation menu"
            >
              <IconMenu size={22} />
            </button>

            <div className="topbar-title">{pageLabel}</div>
            <span className="topbar-workspace-chip">Academic Workspace</span>
          </div>

          <div className="topbar-actions">
            <Link
              to="/settings"
              className={`topbar-status-pill status-${systemStatus}`}
              title="View backend health details"
            >
              <span className="status-dot" />
              <span>
                {systemStatus === 'online'
                  ? 'System Online'
                  : systemStatus === 'offline'
                    ? 'Backend Offline'
                    : 'Connecting...'}
              </span>
            </Link>

            <Link
              to={user ? '/settings' : '/login'}
              className="topbar-user-pill"
              title={user ? 'View account settings' : 'Sign in with Google / GitHub SSO'}
            >
              <span className="user-avatar-circle">
                <IconUser size={15} />
              </span>
              <span className="user-pill-label">{userLabel}</span>
            </Link>
          </div>
        </header>

        <main className="app-content">{children}</main>
      </div>
    </div>
  )
}
