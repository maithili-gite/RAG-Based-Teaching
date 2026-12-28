import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import {
  IconDatabase,
  IconGitHub,
  IconGoogle,
  IconSparkles,
  IconTranscript,
} from '../../components/Icons/Icons'
import './AuthPages.css'

export default function SignupPage() {
  const navigate = useNavigate()
  const { isConfigured, signInWithProvider, signUpWithEmail } = useAuth()
  const [fullName, setFullName] = useState('')
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')
  const [successMsg, setSuccessMsg] = useState('')

  const handleOAuth = async (provider) => {
    setError('')
    setSubmitting(true)
    try {
      await signInWithProvider(provider)
    } catch (err) {
      setError(err.message || `Failed to start ${provider} sign-up.`)
      setSubmitting(false)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!fullName.trim() || !email.trim() || password.length < 6) {
      setError('Provide your name, a valid email, and a password of at least 6 characters.')
      return
    }
    setError('')
    setSuccessMsg('')
    setSubmitting(true)
    try {
      const data = await signUpWithEmail(email.trim(), password, {
        full_name: fullName.trim(),
      })
      if (data?.session) {
        navigate('/dashboard')
      } else {
        setSuccessMsg('Account created! Check your email to confirm your address, or continue to the workspace.')
      }
    } catch (err) {
      setError(err.message || 'Sign-up failed.')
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
          <span className="auth-pill">Academic Edition</span>
          <h1>Master Your Courses With Citation-Backed AI</h1>
          <p className="auth-showcase-lead">
            Transform lecture recordings into an instant, verifiable knowledge base
            with timestamped answers and PDF study guides.
          </p>

          <div className="auth-feature-stack">
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconSparkles size={18} />
              </span>
              <div>
                <strong>Fast Groq Whisper Transcription</strong>
                <span>Segment timestamps extracted automatically in seconds</span>
              </div>
            </div>
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconDatabase size={18} />
              </span>
              <div>
                <strong>Hybrid Vector Retrieval</strong>
                <span>FastEmbed + pgvector + full-text keyword precision</span>
              </div>
            </div>
            <div className="auth-feature-row">
              <span className="auth-feature-icon">
                <IconTranscript size={18} />
              </span>
              <div>
                <strong>One-Click PDF Study Notes</strong>
                <span>Auto-generated summaries, slide keyframes &amp; Mermaid diagrams</span>
              </div>
            </div>
          </div>
        </div>

        <div className="auth-showcase-footer">
          <span>$0/month Cloud Stack</span>
          <span>Groq + Supabase + Vercel</span>
        </div>
      </section>

      <section className="auth-form-panel">
        <div className="auth-card">
          <div className="auth-tabs">
            <Link to="/login" className="auth-tab">
              Sign In
            </Link>
            <Link to="/signup" className="auth-tab active">
              Sign Up
            </Link>
          </div>

          <div className="auth-card-header">
            <h2>Create your account</h2>
            <p>Start indexing lectures in seconds</p>
          </div>

          <div className="sso-buttons-grid">
            <button
              type="button"
              className="btn btn-outline sso-btn"
              onClick={() => handleOAuth('google')}
              disabled={submitting}
            >
              <IconGoogle size={16} />
              <span>Google</span>
            </button>
            <button
              type="button"
              className="btn btn-outline sso-btn"
              onClick={() => handleOAuth('github')}
              disabled={submitting}
            >
              <IconGitHub size={16} />
              <span>GitHub</span>
            </button>
          </div>

          <div className="auth-divider">or register with email</div>

          {!isConfigured && (
            <div className="auth-notice info">
              SSO is optional. Add <code>VITE_SUPABASE_URL</code> &amp;{' '}
              <code>VITE_SUPABASE_ANON_KEY</code> in Vercel to enable Supabase Auth, or
              continue directly into the workspace below.
            </div>
          )}

          {error && (
            <div className="auth-notice error" role="alert">
              {error}
            </div>
          )}

          {successMsg && (
            <div className="auth-notice info" role="status">
              {successMsg}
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
              <label htmlFor="signup-email">Academic Email</label>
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
                placeholder="Create a strong password"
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
              <span>{submitting ? 'Creating account...' : 'Create Free Account'}</span>
            </button>
          </form>

          <div className="auth-links-footer">
            <span>
              Already have an account? <Link to="/login">Sign in</Link>
            </span>
            <Link to="/dashboard" className="auth-guest-link">
              Continue directly to Workspace &rarr;
            </Link>
          </div>
        </div>
      </section>
    </div>
  )
}
