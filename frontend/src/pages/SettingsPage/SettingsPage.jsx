import { useEffect, useState } from 'react'
import { checkBackendHealth } from '../../services/api'
import { IconCheckCircle, IconDatabase, IconSettings } from '../../components/Icons/Icons'
import './SettingsPage.css'

export default function SettingsPage() {
  const [backendStatus, setBackendStatus] = useState('checking')
  const [backendMessage, setBackendMessage] = useState('Checking backend connection...')

  const verifyBackend = async () => {
    setBackendStatus('checking')
    setBackendMessage('Checking backend connection...')
    try {
      const data = await checkBackendHealth()
      setBackendStatus('connected')
      setBackendMessage(data.message || 'Backend is running')
    } catch {
      setBackendStatus('disconnected')
      setBackendMessage('Backend is unreachable. Start FastAPI on port 8000 to connect.')
    }
  }

  useEffect(() => {
    verifyBackend()
  }, [])

  const apiBaseUrl = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'

  return (
    <div className="settings-page">
      <div className="page-header">
        <h1 className="page-title">Settings</h1>
        <p className="page-subtitle">
          Monitor backend connectivity, AI model configuration, and application details.
        </p>
      </div>

      <div className="settings-grid">
        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconCheckCircle size={20} />
            </span>
            <div>
              <h2>Backend Status</h2>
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
              Refresh Status
            </button>
          </div>
          <p className="settings-detail-text">{backendMessage}</p>
        </section>

        <section className="card settings-card">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconDatabase size={20} />
            </span>
            <div>
              <h2>AI Model Status</h2>
              <p>Transcription, embeddings, and LLM pipeline</p>
            </div>
          </div>

          <div className="settings-status-row">
            <span className="status-pill status-connected">Cloud Native ($0/mo)</span>
          </div>
          <p className="settings-detail-text">
            Groq Whisper (large-v3-turbo), FastEmbed (BAAI/bge-small-en-v1.5), Supabase PostgreSQL + pgvector, and Groq Llama 3.1 8B Instant.
          </p>
        </section>

        <section className="card settings-card settings-card-wide">
          <div className="settings-card-header">
            <span className="settings-icon">
              <IconSettings size={20} />
            </span>
            <div>
              <h2>Application Information</h2>
              <p>Environment and frontend configuration</p>
            </div>
          </div>

          <dl className="info-list">
            <div className="info-row">
              <dt>Application Name</dt>
              <dd>RAG-Based AI Teaching Assistant</dd>
            </div>
            <div className="info-row">
              <dt>Frontend Stack</dt>
              <dd>React.js + Vite + React Router DOM + Axios</dd>
            </div>
            <div className="info-row">
              <dt>Backend API URL</dt>
              <dd>{apiBaseUrl}</dd>
            </div>
            <div className="info-row">
              <dt>Development Phase</dt>
              <dd>Frontend UI &amp; Navigation</dd>
            </div>
          </dl>
        </section>
      </div>
    </div>
  )
}
