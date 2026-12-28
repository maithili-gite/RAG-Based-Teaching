import { useState } from 'react'
import Sidebar from '../Sidebar/Sidebar'
import { IconMenu } from '../Icons/Icons'
import './AppLayout.css'

export default function AppLayout({ children }) {
  const [sidebarOpen, setSidebarOpen] = useState(false)

  return (
    <div className="app-shell">
      <Sidebar isOpen={sidebarOpen} onClose={() => setSidebarOpen(false)} />

      <div className="app-main">
        <header className="app-topbar">
          <button
            type="button"
            className="mobile-menu-btn"
            onClick={() => setSidebarOpen(true)}
            aria-label="Open navigation menu"
          >
            <IconMenu size={22} />
          </button>

          <div className="topbar-title">RAG-Based AI Teaching Assistant</div>
        </header>

        <main className="app-content">{children}</main>
      </div>
    </div>
  )
}
