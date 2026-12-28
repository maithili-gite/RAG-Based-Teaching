import { useState } from 'react'
import { Link, useLocation, useNavigate } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import {
  IconArrowRight,
  IconChat,
  IconSparkles,
} from '../../components/Icons/Icons'
import './AuthPages.css'

export default function LoginPage() {
  const navigate = useNavigate()
  const location = useLocation()
  const { signIn } = useAuth()
  const [email, setEmail] = useState('')
  const [password, setPassword] = useState('')
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState('')

  const destination = location.state?.from?.pathname || '/dashboard'

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!email.trim() || !password) {
      setError('Enter both your email and password.')
      return
    }
    setError('')
    setSubmitting(true)
    try {
      await signIn(email.trim(), password)
      navigate(destination, { replace: true })
    } catch (err) {
      setError(
        err.response?.data?.detail || err.message || 'Invalid email or password.',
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
          <span className="auth-pill">Personal Academic Workspace</span>
          <h1>Your Private Lecture Library, Grounded Answers &amp; PDF Notes</h1>
          <p className="auth-showcase-lead">
            Every registered account has its own private Supabase video library,
            chat context, slide keyframes, and real diagram PDF study guides.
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
              <span>Video Diagrams &amp; PDF</span>
            </div>
          </div>
        </div>

        <div className="auth-showcase-footer">
          <span>Private Per-User Storage</span>
          <span>Saved in Supabase</span>
        </div>
      </section>

      <section className="auth-form-panel">
        <div className="auth-card">
          <div className="auth-tabs">
            <Link to="/login" className="auth-tab active">
              Sign In
            </Link>
            <Link to="/signup" className="auth-tab">
              Register
            </Link>
          </div>

          <div className="auth-card-header">
            <h2>Welcome back</h2>
            <p>Sign in with your registered email and password</p>
          </div>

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
              Don&apos;t have an account? <Link to="/signup">Register now</Link>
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
