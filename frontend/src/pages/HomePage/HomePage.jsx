import { Link } from 'react-router-dom'
import Navbar from '../../components/Navbar/Navbar'
import {
  IconSparkles,
  IconUpload,
  IconChat,
  IconTranscript,
  IconDatabase,
  IconArrowRight,
  IconVideo,
} from '../../components/Icons/Icons'
import './HomePage.css'

const features = [
  {
    icon: IconUpload,
    title: 'Lecture Video Ingestion',
    description:
      'Upload recorded lectures, tutorials, or course modules in common video formats for structured indexing.',
  },
  {
    icon: IconTranscript,
    title: 'Timestamped Transcripts',
    description:
      'Automatically browse and search full lecture transcripts with exact timestamps for quick revision.',
  },
  {
    icon: IconChat,
    title: 'Grounded AI Q&A',
    description:
      'Ask natural-language questions and receive answers grounded strictly in your course material with source citations.',
  },
  {
    icon: IconDatabase,
    title: 'Vector Knowledge Base',
    description:
      'Lecture content is segmented and indexed into semantic chunks for accurate retrieval across long recordings.',
  },
]

const ragSteps = [
  {
    step: '01',
    title: 'Upload Video',
    description: 'Upload a lecture video along with its title and course description.',
  },
  {
    step: '02',
    title: 'Transcribe & Chunk',
    description: 'Audio is transcribed with timestamps and split into semantic text segments.',
  },
  {
    step: '03',
    title: 'Embed & Store',
    description: 'Segments are converted into vector embeddings and stored in a searchable index.',
  },
  {
    step: '04',
    title: 'Retrieve & Answer',
    description: 'When you ask a question, relevant segments are retrieved to generate a cited answer.',
  },
]

export default function HomePage() {
  return (
    <div className="home-page">
      <Navbar />

      <section className="hero-section">
        <div className="hero-inner">
          <div className="hero-badge">
            <IconSparkles size={16} />
            <span>Retrieval-Augmented Generation for Education</span>
          </div>
          <h1 className="hero-title">RAG-Based AI Teaching Assistant</h1>
          <p className="hero-description">
            Turn lecture videos into an interactive, searchable study companion.
            Upload course recordings, explore timestamped transcripts, and ask
            questions backed by exact video sources.
          </p>
          <div className="hero-actions">
            <Link to="/dashboard" className="btn btn-primary hero-cta">
              <span>Get Started</span>
              <IconArrowRight size={18} />
            </Link>
          </div>
        </div>
      </section>

      <section className="home-section">
        <div className="section-inner">
          <div className="section-heading">
            <h2>Platform Features</h2>
            <p>
              Designed for students and educators to navigate video-based
              courses efficiently.
            </p>
          </div>
          <div className="features-grid">
            {features.map((item) => {
              const IconComponent = item.icon
              return (
                <div key={item.title} className="card feature-card">
                  <div className="feature-icon">
                    <IconComponent size={22} />
                  </div>
                  <h3>{item.title}</h3>
                  <p>{item.description}</p>
                </div>
              )
            })}
          </div>
        </div>
      </section>

      <section className="home-section rag-section">
        <div className="section-inner">
          <div className="section-heading">
            <h2>How the RAG System Works</h2>
            <p>
              Retrieval-Augmented Generation combines semantic search with
              language models so answers stay accurate to your lectures.
            </p>
          </div>
          <div className="rag-grid">
            {ragSteps.map((item) => (
              <div key={item.step} className="card rag-card">
                <span className="rag-step-number">{item.step}</span>
                <h3>{item.title}</h3>
                <p>{item.description}</p>
              </div>
            ))}
          </div>
        </div>
      </section>

      <footer className="home-footer">
        <div className="section-inner footer-inner">
          <span>RAG-Based AI Teaching Assistant</span>
          <span>Built with React, Vite &amp; FastAPI</span>
        </div>
      </footer>
    </div>
  )
}
