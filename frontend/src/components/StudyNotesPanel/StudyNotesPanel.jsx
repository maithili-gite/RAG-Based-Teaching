import { useEffect, useState } from 'react'
import mermaid from 'mermaid'
import {
  downloadVideoNotesPdf,
  generateVideoNotes,
} from '../../services/api'
import { IconClock, IconSparkles, IconTranscript } from '../Icons/Icons'
import './StudyNotesPanel.css'

mermaid.initialize({
  startOnLoad: false,
  theme: 'neutral',
  securityLevel: 'strict',
})

export default function StudyNotesPanel({
  videoId,
  videoTitle,
  canGenerate,
  onJumpToTimestamp,
  compact = false,
}) {
  const [notesData, setNotesData] = useState(null)
  const [mermaidSvg, setMermaidSvg] = useState('')
  const [isGenerating, setIsGenerating] = useState(false)
  const [isDownloading, setIsDownloading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setNotesData(null)
    setMermaidSvg('')
    setError('')
  }, [videoId])

  useEffect(() => {
    let active = true
    const diagram = notesData?.notes?.mermaid_diagram
    if (!diagram) {
      setMermaidSvg('')
      return
    }

    const renderDiagram = async () => {
      try {
        const renderId = `notes_mermaid_${Date.now()}`
        const { svg } = await mermaid.render(renderId, diagram)
        if (active) setMermaidSvg(svg)
      } catch {
        if (active) setMermaidSvg('')
      }
    }
    renderDiagram()
    return () => {
      active = false
    }
  }, [notesData])

  const handleGenerate = async () => {
    if (!videoId || !canGenerate || isGenerating) return
    setIsGenerating(true)
    setError('')
    try {
      const data = await generateVideoNotes(videoId, true)
      setNotesData(data)
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          'Failed to generate study notes. Ensure transcription is complete.',
      )
    } finally {
      setIsGenerating(false)
    }
  }

  const handleDownloadPdf = async () => {
    if (!videoId || !canGenerate || isDownloading) return
    setIsDownloading(true)
    setError('')
    try {
      const blob = await downloadVideoNotesPdf(
        videoId,
        notesData
          ? { notes: notesData.notes, keyframes: notesData.keyframes }
          : { include_keyframes: true },
      )
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      const safeName = (videoTitle || 'lecture')
        .replace(/[^a-z0-9-_ ]/gi, '_')
        .trim()
        .replace(/\s+/g, '_')
      link.href = url
      link.download = `${safeName}_notes.pdf`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(
        err.response?.data?.detail || 'Failed to export PDF notes.',
      )
    } finally {
      setIsDownloading(false)
    }
  }

  return (
    <div className={`study-notes-panel ${compact ? 'compact' : ''}`}>
      <div className="study-notes-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canGenerate || isGenerating}
          onClick={handleGenerate}
        >
          <IconSparkles size={15} />
          <span>{isGenerating ? 'Generating...' : 'Generate Notes & Slides'}</span>
        </button>
        <button
          type="button"
          className="btn btn-outline"
          disabled={!canGenerate || isDownloading}
          onClick={handleDownloadPdf}
        >
          <IconTranscript size={15} />
          <span>{isDownloading ? 'Exporting PDF...' : 'Download PDF'}</span>
        </button>
      </div>

      {error && (
        <div className="study-notes-error" role="alert">
          {error}
        </div>
      )}

      {!notesData ? (
        <div className="study-notes-placeholder">
          <IconSparkles size={20} />
          <p>
            {canGenerate
              ? 'Generate structured AI study notes, concept flow diagrams, and slide keyframes, then download as a styled PDF.'
              : 'Complete video transcription first to generate study notes and PDF.'}
          </p>
        </div>
      ) : (
        <div className="study-notes-body">
          {notesData.notes?.summary && (
            <section className="notes-block">
              <h3>Executive Summary</h3>
              <p>{notesData.notes.summary}</p>
            </section>
          )}

          {notesData.notes?.key_concepts?.length > 0 && (
            <section className="notes-block">
              <h3>Key Concepts</h3>
              <ul>
                {notesData.notes.key_concepts.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ul>
            </section>
          )}

          {notesData.notes?.takeaways?.length > 0 && (
            <section className="notes-block">
              <h3>Study Takeaways</h3>
              <ol>
                {notesData.notes.takeaways.map((item, idx) => (
                  <li key={idx}>{item}</li>
                ))}
              </ol>
            </section>
          )}

          {notesData.keyframes?.length > 0 && (
            <section className="notes-block">
              <h3>Lecture Slide Keyframes</h3>
              <div className="keyframes-grid">
                {notesData.keyframes.map((kf, idx) => (
                  <div key={idx} className="keyframe-card">
                    <img
                      src={`data:image/jpeg;base64,${kf.image_base64}`}
                      alt={`Lecture frame at ${kf.label}`}
                    />
                    {onJumpToTimestamp ? (
                      <button
                        type="button"
                        className="keyframe-ts-btn"
                        onClick={() => onJumpToTimestamp(kf.timestamp)}
                      >
                        <IconClock size={12} />
                        <span>Jump to {kf.label}</span>
                      </button>
                    ) : (
                      <span className="keyframe-ts-label">
                        <IconClock size={12} />
                        <span>{kf.label}</span>
                      </span>
                    )}
                  </div>
                ))}
              </div>
            </section>
          )}

          {notesData.notes?.mermaid_diagram && (
            <section className="notes-block">
              <h3>Concept Flow Diagram</h3>
              {mermaidSvg ? (
                <div
                  className="mermaid-svg-container"
                  dangerouslySetInnerHTML={{ __html: mermaidSvg }}
                />
              ) : (
                <pre className="mermaid-code-fallback">
                  {notesData.notes.mermaid_diagram}
                </pre>
              )}
            </section>
          )}
        </div>
      )}
    </div>
  )
}
