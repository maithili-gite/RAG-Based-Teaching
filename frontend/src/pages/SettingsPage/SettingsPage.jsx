import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { useAuth } from '../../context/AuthContext'
import { checkBackendHealth } from '../../services/api'
import {
  IconCheckCircle,
  IconDatabase,
  IconRefresh,
  IconSettings,
  IconUser,
} from '../../components/Icons/Icons'
import './SettingsPage.css'

const AI_STACK = [
  { name: 'Groq Whisper large-v3-turbo', role: 'Cloud audio transcription + timestamps' },
  { name: 'FastEmbed BAAI/bge-small-en-v1.5', role: '384-dim CPU vector embeddings' },
  { name: 'Supabase PostgreSQL + pgvector', role: 'Hybrid cosine + full-text retrieval' },
  { name: 'Groq LLM + SSE Streaming', role: 'Grounded Q&A + study notes synthesis' },
  { name: 'FFmpeg + fpdf2 + Mermaid', role: 'Slide keyframes, diagrams & PDF notes' },
]

export default function SettingsPage() {
  const { user, isConfigured, signOut } = useAuth()
  const [backendStatus, setBackendStatus] = useState('checking')
  const [backendMessage, setBackendMessage] = useState('Checking backend connection...')
  const [latencyMs, setLatencyMs] = useState(null)
  const [environment, setEnvironment] = useState('—')

  const verifyBackend = async () => {
    setBackendStatus('checking')
    setBackendMessage('Checking backend connection...')
    try {
      const data = await checkBackendHealth()
      setBackendStatus('connected')
      setBackendMessage(data.message || 'Backend is running')
      setLatencyMs(data.latencyMs ?? null)
      setEnvironment(data.environment || 'production')
    } catch {
      setBackendStatus('disconnected')
      setLatencyMs(null)
      setBackendMessage(
        'Backend is unreachable. Ensure Render/FastAPI is awake and CORS_ORIGINS includes this frontend URL.',
      )
    }
  }

  useEffect(() => {
    verifyBackend()
  }, [])

  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

  return (
    <div className="settings-page">
      <div className="page-header">
        <h1 className="page-title">Settings &amp; Account</h1>
        <p className="page-subtitle">
          Manage SSO authentication, monitor live RAG backend health, and inspect your cloud AI stack.
        </p>
      </div>

      <div className="settings-grid">
        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconUser size={20} />
            </span>
            <div>
              <h2>Account &amp; SSO Profile</h2>
              <p>{isConfigured ? 'Supabase Auth enabled' : 'Guest Workspace Mode'}</p>
            </div>
          </div>

          <div className="settings-status-row">
            <span
              className={`status-pill ${
                user ? 'status-connected' : 'status-checking'
              }`}
            >
              {user ? 'Signed In (SSO)' : 'Guest Mode'}
            </span>
            {user ? (
              <button type="button" className="btn btn-outline" onClick={signOut}>
                Sign Out
              </button>
            ) : (
              <Link to="/login" className="btn btn-dark">
                Sign In / Sign Up
              </Link>
            )}
          </div>
          <p className="settings-detail-text">
            {user
              ? `Signed in as ${user.user_metadata?.full_name || user.email}`
              : 'You can use all lecture upload, preview, RAG chat, and PDF notes features without signing in, or link Google/GitHub SSO via Supabase Auth.'}
          </p>
        </section>

        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconCheckCircle size={20} />
            </span>
            <div>
              <h2>Live Backend Health Status</h2>
              <p>FastAPI health check ({apiBaseUrl}/api/health)</p>
            </div>
          </div>

          <div className="settings-status-row">
            <span className={`status-pill status-${backendStatus}`}>
              {backendStatus === 'connected' && 'Connected'}
              {backendStatus === 'disconnected' && 'Disconnected'}
              {backendStatus === 'checking' && 'Checking...'}
            </span>
            <button type="button" className="btn btn-outline" onClick={verifyBackend}>
              <IconRefresh size={14} />
              <span>Refresh</span>
            </button>
          </div>

          <div className="health-metrics-row">
            <div className="health-metric-box">
              <span>API Latency</span>
              <strong>{latencyMs != null ? `${latencyMs} ms` : '—'}</strong>
            </div>
            <div className="health-metric-box">
              <span>Environment</span>
              <strong>{environment}</strong>
            </div>
          </div>
          <p className="settings-detail-text">{backendMessage}</p>
        </section>

        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconDatabase size={20} />
            </span>
            <div>
              <h2>AI &amp; Cloud Stack</h2>
              <p>Active $0/month production pipeline</p>
            </div>
          </div>

          <ul className="stack-status-list">
            {AI_STACK.map((item) => (
              <li key={item.name} className="stack-status-item">
                <div>
                  <strong>{item.name}</strong>
                  <span>{item.role}</span>
                </div>
                <span className="status-pill status-connected">Active</span>
              </li>
            ))}
          </ul>
        </section>

        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconSettings size={20} />
            </span>
            <div>
              <h2>Application Information</h2>
              <p>Deployment and frontend configuration</p>
            </div>
          </div>

          <dl className="info-list">
            <div className="info-row">
              <dt>Application Name</dt>
              <dd>LectureAI — RAG Teaching Assistant</dd>
            </div>
            <div className="info-row">
              <dt>Frontend Hosting</dt>
              <dd>React + Vite (Vercel)</dd>
            </div>
            <div className="info-row">
              <dt>Backend API URL</dt>
              <dd>{apiBaseUrl}</dd>
            </div>
            <div className="info-row">
              <dt>Storage &amp; Vector DB</dt>
              <dd>Supabase Storage + pgvector</dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  )
}
