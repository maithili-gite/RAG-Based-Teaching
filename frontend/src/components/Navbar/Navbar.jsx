import { useState } from 'react'
import { NavLink, Link } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { IconSparkles, IconMenu, IconClose } from '../Icons/Icons'
import './Navbar.css'

export default function Navbar() {
  const [menuOpen, setMenuOpen] = useState(false)
  const { user } = useAuth()

  return (
    <header className="top-navbar">
      <div className="navbar-inner">
        <Link to="/" className="navbar-brand">
          <span className="navbar-logo">
            <IconSparkles size={20} />
          </span>
          <span>LectureAI</span>
        </Link>

        <button
          type="button"
          className="navbar-toggle"
          onClick={() => setMenuOpen((prev) => !prev)}
          aria-label="Toggle navigation"
        >
          {menuOpen ? <IconClose size={22} /> : <IconMenu size={22} />}
        </button>

        <nav className={`navbar-links ${menuOpen ? 'open' : ''}`}>
          <NavLink to="/" end onClick={() => setMenuOpen(false)}>
            Home
          </NavLink>
          <NavLink to="/dashboard" onClick={() => setMenuOpen(false)}>
            Dashboard
          </NavLink>
          <NavLink to="/upload" onClick={() => setMenuOpen(false)}>
            Upload Lecture
          </NavLink>
          <NavLink to="/videos" onClick={() => setMenuOpen(false)}>
            My Videos
          </NavLink>
          <NavLink to="/chat" onClick={() => setMenuOpen(false)}>
            AI Chat
          </NavLink>
          <NavLink to={user ? '/settings' : '/login'} onClick={() => setMenuOpen(false)}>
            {user ? 'Account' : 'Sign In'}
          </NavLink>
        </nav>
      </div>
    </header>
  )
}
