import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import {
  IconDatabase,
  IconSparkles,
  IconTranscript,
} from '../../components/Icons/Icons'
import './AuthPages.css'

export default function SignupPage() {
  const navigate = useNavigate()
  const { signUp } = useAuth()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!fullName.trim() || !email.trim() || password.length < 6) {
      setError('Provide your full name, a valid email, and a password of at least 6 characters.')
      return
    }
    setError('')
    setSubmitting(true)
    try {
      await signUp(fullName.trim(), email.trim(), password)
      navigate('/dashboard', { replace: true })
    } catch (err) {
      setError(
        err.response?.data?.detail || err.message || 'Registration failed.',
      )
    } finally {
      setSubmitting(false)
    }
  }

  return (
    <div className="auth-split-page">
      <section className="auth-showcase-panel">
        <Link to="/" className="auth-brand">
          <span className="auth-brand-logo">
            <IconSparkles size={20} />
          </span>
          <div>
            <span className="auth-brand-title">LectureAI</span>
            <span className="auth-brand-sub">RAG Companion</span>
          </div>
        </Link>

        <div className="auth-showcase-body">
          <span className="auth-pill">Private Account Workspace</span>
          <h1>Master Your Courses With Citation-Backed AI</h1>
          <p className="auth-showcase-lead">
            Create your account to keep all your uploaded lectures, chat context,
            extracted facts, and visual PDF study notes securely isolated to you.
          </p>

          <div className="auth-feature-stack">
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconSparkles size={18} />
              </span>
              <div>
                <strong>Personal Cloud Video Storage</strong>
                <span>Every user has their own private Supabase video library</span>
              </div>
            </div>
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconDatabase size={18} />
              </span>
              <div>
                <strong>Context-Aware Hybrid Retrieval</strong>
                <span>Remembers multi-turn conversation context for accurate follow-ups</span>
              </div>
            </div>
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconTranscript size={18} />
              </span>
              <div>
                <strong>Visual PDF Notes &amp; Real Diagrams</strong>
                <span>Rendered concept flowcharts, video slide frames &amp; extracted facts</span>
              </div>
            </div>
          </div>
        </div>

        <div className="auth-showcase-footer">
          <span>Supabase User Accounts</span>
          <span>Groq + pgvector + Vercel</span>
        </div>
      </section>

      <section className="auth-form-panel">
        <div className="auth-card">
          <div className="auth-tabs">
            <Link to="/login" className="auth-tab">
              Sign In
            </Link>
            <Link to="/signup" className="auth-tab active">
              Register
            </Link>
          </div>

          <div className="auth-card-header">
            <h2>Create your account</h2>
            <p>Saved directly in your Supabase workspace</p>
          </div>

          {error && (
            <div className="auth-notice error" role="alert">
              {error}
            </div>
          )}

          <form className="auth-form" onSubmit={handleSubmit}>
            <div className="auth-field">
              <label htmlFor="signup-name">Full Name</label>
              <input
                id="signup-name"
                type="text"
                placeholder="Alex Rivera"
                value={fullName}
                onChange={(e) => setFullName(e.target.value)}
                disabled={submitting}
              />
            </div>

            <div className="auth-field">
              <label htmlFor="signup-email">Email Address</label>
              <input
                id="signup-email"
                type="email"
                placeholder="name@university.edu"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={submitting}
              />
            </div>

            <div className="auth-field">
              <label htmlFor="signup-password">Password</label>
              <input
                id="signup-password"
                type="password"
                placeholder="At least 6 characters"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
              />
            </div>

            <button
              type="submit"
              className="btn btn-primary auth-submit-btn"
              disabled={submitting}
            >
              <span>{submitting ? 'Creating account...' : 'Register & Open Workspace'}</span>
            </button>
          </form>

          <div className="auth-links-footer">
            <span>
              Already have an account? <Link to="/login">Sign in</Link>
            </span>
            <Link to="/" className="auth-guest-link">
              &larr; Back to Home
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}
