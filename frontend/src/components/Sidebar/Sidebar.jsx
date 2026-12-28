import { NavLink, Link } from 'react-router-dom'
import {
  IconHome,
  IconDashboard,
  IconUpload,
  IconVideo,
  IconChat,
  IconTranscript,
  IconSettings,
  IconSparkles,
  IconClose,
} from '../Icons/Icons'
import './Sidebar.css'

const navItems = [
  { to: '/', label: 'Home', icon: IconHome },
  { to: '/dashboard', label: 'Dashboard', icon: IconDashboard },
  { to: '/upload', label: 'Upload Lecture', icon: IconUpload },
  { to: '/videos', label: 'My Videos', icon: IconVideo },
  { to: '/chat', label: 'AI Chat', icon: IconChat },
  { to: '/transcript', label: 'Transcripts', icon: IconTranscript },
  { to: '/settings', label: 'Settings', icon: IconSettings },
]

export default function Sidebar({ isOpen, onClose }) {
  return (
    <>
      {isOpen && <div className="sidebar-backdrop" onClick={onClose} />}
      <aside className={`sidebar ${isOpen ? 'sidebar-open' : ''}`}>
        <div className="sidebar-header">
          <Link to="/" className="sidebar-brand" onClick={onClose}>
            <span className="sidebar-logo">
              <IconSparkles size={20} />
            </span>
            <div className="sidebar-brand-text">
              <span className="brand-title">LectureAI</span>
              <span className="brand-subtitle">RAG Companion</span>
            </div>
          </Link>
          <button
            type="button"
            className="sidebar-close-btn"
            onClick={onClose}
            aria-label="Close navigation menu"
          >
            <IconClose size={20} />
          </button>
        </div>

        <nav className="sidebar-nav" aria-label="Main navigation">
          {navItems.map((item) => {
            const IconComponent = item.icon
            return (
              <NavLink
                key={item.to}
                to={item.to}
                end={item.to === '/'}
                className={({ isActive }) =>
                  `sidebar-link ${isActive ? 'active' : ''}`
                }
                onClick={onClose}
              >
                <IconComponent size={18} />
                <span>{item.label}</span>
              </NavLink>
            )
          })}
        </nav>

        <div className="sidebar-footer">
          <Link
            to="/upload"
            className="btn btn-primary sidebar-upload-cta"
            onClick={onClose}
          >
            <IconUpload size={17} />
            <span>Upload Lecture</span>
          </Link>
        </div>
      </aside>
    </>
  )
}
