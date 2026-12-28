import { useState } from 'react'
import { Link } from 'react-router-dom'
import Navbar from '../../components/Navbar/Navbar'
import {
  IconSparkles,
  IconUpload,
  IconChat,
  IconTranscript,
  IconDatabase,
  IconArrowRight,
  IconClock,
  IconCheckCircle,
  IconUser,
} from '../../components/Icons/Icons'
import { useAuth } from '../../context/AuthContext'
import './HomePage.css'

const ragSteps = [
  {
    step: '01',
    icon: IconUpload,
    title: 'Upload & Preview Lecture',
    description:
      'Drag-and-drop MP4, MOV, AVI, or MKV lectures with instant browser video preview and direct Supabase cloud storage.',
    detail:
      'Step 1 — Upload & Preview: Videos stream safely in 1 MB chunks to cloud storage so you can preview them immediately.',
  },
  {
    step: '02',
    icon: IconTranscript,
    title: 'Fast Whisper Transcription',
    description:
      'FFmpeg extracts lightweight 16 kHz mono MP3 audio and Groq Whisper large-v3-turbo generates exact segment timestamps.',
    detail:
      'Step 2 — Cloud Whisper STT: Word and segment timestamps are stored as JSONB in PostgreSQL for instant transcript search.',
  },
  {
    step: '03',
    icon: IconDatabase,
    title: 'Hybrid Vector Indexing',
    description:
      'FastEmbed CPU embeddings + Supabase pgvector cosine search + PostgreSQL full-text keyword matching.',
    detail:
      'Step 3 — Hybrid Indexing: 384-dim semantic vectors paired with GIN full-text search ensure exact technical recall.',
  },
  {
    step: '04',
    icon: IconChat,
    title: 'Grounded Chat & PDF Notes',
    description:
      'Stream cited answers with clickable timestamps, Mermaid concept flowcharts, FFmpeg slide keyframes, and PDF export.',
    detail:
      'Step 4 — Grounded Q&A & Notes: Every answer stays strictly grounded in your lecture and exports as study notes PDF.',
  },
]

export default function HomePage() {
  const [activeStage, setActiveStage] = useState(0)
  const { user } = useAuth()

  return (
    <div className="home-page">
      <Navbar />

      <section className="hero-section-stitch">
        <div className="hero-stitch-inner">
          <div className="hero-left-card card">
            <div className="hero-pill-badge">
              <IconSparkles size={15} />
              <span>AI-Powered Lecture Companion</span>
            </div>
            <h1 className="hero-stitch-title">
              Turn Every Lecture Into Grounded Answers &amp; Study Notes
            </h1>
            <p className="hero-stitch-desc">
              Upload recorded lectures, preview them immediately, explore
              timestamped transcripts, stream citation-backed answers, and
              export PDF study guides with slide keyframes and diagrams.
            </p>
            <div className="hero-stitch-actions">
              <Link to={user ? '/dashboard' : '/signup'} className="btn btn-primary hero-cta-btn">
                <span>{user ? 'Open Dashboard' : 'Create Account'}</span>
                <IconArrowRight size={17} />
              </Link>
              {!user && (
                <Link to="/login" className="btn btn-outline hero-sso-btn">
                  <IconUser size={16} />
                  <span>Sign In</span>
                </Link>
              )}
            </div>
          </div>

          <div className="hero-right-card card">
            <div className="hero-sample-header">
              <span className="hero-sample-title">
                <IconCheckCircle size={16} />
                <span>Grounded RAG Response</span>
              </span>
              <span className="hero-course-chip">CS-229 • 14:22</span>
            </div>

            <div className="hero-query-box">
              <span className="hero-query-label">STUDENT QUERY</span>
              <p>
                How does gradient descent avoid local minima in high-dimensional
                loss landscapes?
              </p>
            </div>

            <div className="hero-answer-box">
              <p>
                In high-dimensional spaces, critical points are predominantly{' '}
                <mark>saddle points</mark> rather than true local minima.
                Stochastic mini-batch noise helps escape them efficiently.
              </p>
              <div className="hero-citation-chips">
                <span className="hero-chip">
                  <IconClock size={12} />
                  <span>14:18 - 15:04</span>
                </span>
                <span className="hero-chip-muted">
                  <IconTranscript size={12} />
                  <span>Slide Keyframe + PDF</span>
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>

      <section className="home-pipeline-section">
        <div className="section-inner">
          <div className="pipeline-card card">
            <div className="pipeline-header">
              <div>
                <h2>End-to-End RAG Lecture Pipeline</h2>
                <p>
                  Click any stage below to inspect how LectureAI processes your
                  course materials.
                </p>
              </div>
              <span className="pipeline-speed-pill">Hybrid pgvector + FTS</span>
            </div>

            <div className="pipeline-grid">
              {ragSteps.map((item, idx) => {
                const IconComponent = item.icon
                const isActive = idx === activeStage
                return (
                  <button
                    key={item.step}
                    type="button"
                    className={`pipeline-step-card ${isActive ? 'active' : ''}`}
                    onClick={() => setActiveStage(idx)}
                  >
                    <div className="pipeline-step-top">
                      <span className="pipeline-step-icon">
                        <IconComponent size={18} />
                      </span>
                      <span className="pipeline-step-num">{item.step}</span>
                    </div>
                    <h3>{item.title}</h3>
                    <p>{item.description}</p>
                  </button>
                )
              })}
            </div>

            <div className="pipeline-detail-banner">
              <span>{ragSteps[activeStage].detail}</span>
              <span className="pipeline-stage-count">
                Stage {activeStage + 1} of {ragSteps.length}
              </span>
            </div>
          </div>
        </div>
      </section>

      <footer className="home-footer">
        <div className="section-inner footer-inner">
          <span>LectureAI — RAG-Based AI Teaching Assistant</span>
          <span>Groq Whisper + FastEmbed + Supabase pgvector + Vercel</span>
        </div>
      </footer>
    </div>
  )
}
