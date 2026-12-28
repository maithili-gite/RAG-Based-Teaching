import { useEffect, useState } from 'react'
import {
  downloadVideoNotesPdf,
  generateVideoNotes,
} from '../../services/api'
import { IconClock, IconSparkles, IconTranscript } from '../Icons/Icons'
import './StudyNotesPanel.css'

export default function StudyNotesPanel({
  videoId,
  videoTitle,
  canGenerate,
  onJumpToTimestamp,
  compact = false,
}) {
  const [notesData, setNotesData] = useState(null)
  const [isGenerating, setIsGenerating] = useState(false)
  const [isDownloading, setIsDownloading] = useState(false)
  const [error, setError] = useState('')

  useEffect(() => {
    setNotesData(null)
    setError('')
  }, [videoId])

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
      setError(err.response?.data?.detail || 'Failed to export PDF notes.')
    } finally {
      setIsDownloading(false)
    }
  }

  const importantFactors = notesData?.notes?.important_factors || []
  const factsFallback =
    notesData?.notes?.facts_from_video ||
    notesData?.notes?.key_concepts ||
    []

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
          <span>{isGenerating ? 'Extracting Notes & Diagrams...' : 'Generate Notes & Diagrams'}</span>
        </button>
        <button
          type="button"
          className="btn btn-outline"
          disabled={!canGenerate || isDownloading}
          onClick={handleDownloadPdf}
        >
          <IconTranscript size={15} />
          <span>{isDownloading ? 'Building PDF...' : 'Download PDF'}</span>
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
              ? 'Extract formatted important factors, real concept flow diagrams, and cropped diagram/slide frames directly from this video, then download as a PDF.'
              : 'Complete video transcription first to generate visual study notes and PDF.'}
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

          {importantFactors.length > 0 ? (
            <section className="notes-block">
              <h3>Important Factors &amp; Facts From Video</h3>
              <ul className="factors-list">
                {importantFactors.map((factor, idx) => (
                  <li key={idx} className="factor-item">
                    <div className="factor-header">
                      {factor.timestamp && (
                        <span className="factor-ts">{factor.timestamp}</span>
                      )}
                      <strong>{factor.topic}</strong>
                    </div>
                    <p>{factor.fact}</p>
                  </li>
                ))}
              </ul>
            </section>
          ) : (
            factsFallback.length > 0 && (
              <section className="notes-block">
                <h3>Important Factors &amp; Facts From Video</h3>
                <ul>
                  {factsFallback.map((item, idx) => (
                    <li key={idx}>{item}</li>
                  ))}
                </ul>
              </section>
            )
          )}

          {notesData.notes?.diagram_image_base64 && (
            <section className="notes-block">
              <h3>Lecture Concept Flow Diagram</h3>
              <div className="rendered-diagram-wrap">
                <img
                  src={`data:image/png;base64,${notesData.notes.diagram_image_base64}`}
                  alt={notesData.notes.diagram_title || 'Lecture Concept Flow Diagram'}
                  className="rendered-diagram-img"
                />
              </div>
            </section>
          )}

          {notesData.keyframes?.length > 0 && (
            <section className="notes-block">
              <h3>Visual Slides &amp; Frames Extracted From Video</h3>
              <div className="keyframes-grid">
                {notesData.keyframes.map((kf, idx) => (
                  <div key={idx} className="keyframe-card">
                    <img
                      src={`data:image/jpeg;base64,${kf.image_base64}`}
                      alt={`Lecture frame at ${kf.label}`}
                    />
                    {kf.caption && (
                      <p className="keyframe-caption">&ldquo;{kf.caption}&rdquo;</p>
                    )}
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
        </div>
      )}
    </div>
  )
}
