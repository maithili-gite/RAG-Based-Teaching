import { useState } from 'react'
import { Link, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import {
  IconArrowRight,
  IconChat,
  IconGitHub,
  IconGoogle,
  IconSparkles,
} from '../../components/Icons/Icons'
import './AuthPages.css'

export default function LoginPage() {
  const navigate = useNavigate()
  const { isConfigured, signInWithProvider, signInWithEmail } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const handleOAuth = async (provider) => {
    setError('')
    setSubmitting(true)
    try {
      await signInWithProvider(provider)
    } catch (err) {
      setError(err.message || `Failed to start ${provider} sign-in.`)
      setSubmitting(false)
    }
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter both your email and password.')
      return
    }
    setError('')
    setSubmitting(true)
    try {
      await signInWithEmail(email.trim(), password)
      navigate('/dashboard')
    } catch (err) {
      setError(err.message || 'Sign-in failed.')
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
          <span className="auth-pill">AI-Powered Lecture Companion</span>
          <h1>Turn Every Lecture Into Grounded Answers &amp; Study Notes</h1>
          <p className="auth-showcase-lead">
            Query hours of recorded lectures with instant, citation-backed responses
            pinned to exact video timestamps and downloadable PDF notes.
          </p>

          <div className="auth-preview-card">
            <div className="auth-preview-top">
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: '0.4rem' }}>
                <IconChat size={15} />
                Video RAG Answer
              </span>
              <span className="auth-grounded-pill">Grounded</span>
            </div>
            <p>
              Gradient descent updates parameters iteratively opposite the gradient of
              the loss function. Learning rate alpha controls step size to prevent
              overshooting the local minimum.
            </p>
            <div className="auth-preview-chips">
              <span>14:18 - 15:04</span>
              <span>Slide Keyframe</span>
            </div>
          </div>
        </div>

        <div className="auth-showcase-footer">
          <span>Academic Workspace</span>
          <span>Supabase SSO Ready</span>
        </div>
      </section>

      <section className="auth-form-panel">
        <div className="auth-card">
          <div className="auth-tabs">
            <Link to="/login" className="auth-tab active">
              Sign In
            </Link>
            <Link to="/signup" className="auth-tab">
              Sign Up
            </Link>
          </div>

          <div className="auth-card-header">
            <h2>Welcome back</h2>
            <p>Sign in to your academic workspace</p>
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

          <div className="auth-divider">or continue with email</div>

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

          <form className="auth-form" onSubmit={handleSubmit}>
            <div className="auth-field">
              <label htmlFor="login-email">Email</label>
              <input
                id="login-email"
                type="email"
                placeholder="name@university.edu"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                disabled={submitting}
              />
            </div>

            <div className="auth-field">
              <label htmlFor="login-password">Password</label>
              <input
                id="login-password"
                type="password"
                placeholder="Enter your password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                disabled={submitting}
              />
            </div>

            <button
              type="submit"
              className="btn btn-dark auth-submit-btn"
              disabled={submitting}
            >
              <span>{submitting ? 'Signing in...' : 'Sign In to Workspace'}</span>
              <IconArrowRight size={16} />
            </button>
          </form>

          <div className="auth-links-footer">
            <span>
              Don&apos;t have an account? <Link to="/signup">Create one</Link>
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
