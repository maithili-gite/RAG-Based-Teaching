import { useEffect, useState } from 'react'
import {
  downloadVideoNotesPdf,
  generateStudyMaterials,
  generateVideoNotes,
} from '../../services/api'
import { IconClock, IconClose, IconSparkles, IconTranscript } from '../Icons/Icons'
import './StudyNotesPanel.css'

export default function StudyNotesPanel({
  videoId,
  videoTitle,
  canGenerate,
  onJumpToTimestamp,
  compact = false,
}) {
  const [notesData, setNotesData] = useState(null)
  const [studyMaterials, setStudyMaterials] = useState(null)
  const [activeTab, setActiveTab] = useState('notes')
  const [isGenerating, setIsGenerating] = useState(false)
  const [isGeneratingKit, setIsGeneratingKit] = useState(false)
  const [isDownloading, setIsDownloading] = useState('')
  const [flippedCards, setFlippedCards] = useState({})
  const [quizAnswers, setQuizAnswers] = useState({})
  const [lightboxIdx, setLightboxIdx] = useState(null)
  const [error, setError] = useState('')

  useEffect(() => {
    setNotesData(null)
    setStudyMaterials(null)
    setActiveTab('notes')
    setFlippedCards({})
    setQuizAnswers({})
    setLightboxIdx(null)
    setError('')
  }, [videoId])

  const handleGenerateNotes = async () => {
    if (!videoId || !canGenerate || isGenerating) return
    setIsGenerating(true)
    setError('')
    try {
      const data = await generateVideoNotes(videoId, true)
      setNotesData(data)
      setActiveTab('notes')
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          'Failed to generate notes & visual slides. Ensure transcription is complete.',
      )
    } finally {
      setIsGenerating(false)
    }
  }

  const handleGenerateStudyKit = async () => {
    if (!videoId || !canGenerate || isGeneratingKit) return
    setIsGeneratingKit(true)
    setError('')
    try {
      const data = await generateStudyMaterials(videoId)
      setStudyMaterials(data.study_materials || null)
      setFlippedCards({})
      setQuizAnswers({})
      setActiveTab('flashcards')
    } catch (err) {
      setError(
        err.response?.data?.detail ||
          'Failed to generate flashcards & quiz. Ensure transcription is complete.',
      )
    } finally {
      setIsGeneratingKit(false)
    }
  }

  const handleDownloadPdf = async (slidesOnly = false) => {
    if (!videoId || !canGenerate || isDownloading) return
    setIsDownloading(slidesOnly ? 'slides' : 'full')
    setError('')
    try {
      const blob = await downloadVideoNotesPdf(
        videoId,
        notesData
          ? {
              notes: notesData.notes,
              keyframes: notesData.keyframes,
              study_materials: slidesOnly ? null : studyMaterials,
              slides_only: slidesOnly,
            }
          : { include_keyframes: true, slides_only: slidesOnly },
      )
      const url = URL.createObjectURL(blob)
      const link = document.createElement('a')
      const safeName = (videoTitle || 'lecture')
        .replace(/[^a-z0-9-_ ]/gi, '_')
        .trim()
        .replace(/\s+/g, '_')
      link.href = url
      link.download = `${safeName}${slidesOnly ? '_slides.pdf' : '_study_kit.pdf'}`
      document.body.appendChild(link)
      link.click()
      link.remove()
      URL.revokeObjectURL(url)
    } catch (err) {
      setError(err.response?.data?.detail || 'Failed to export PDF.')
    } finally {
      setIsDownloading('')
    }
  }

  const handleSaveSingleSlide = (kf, idx) => {
    const b64 = kf.slide_card_base64 || kf.image_base64
    if (!b64) return
    const link = document.createElement('a')
    link.href = `data:image/jpeg;base64,${b64}`
    link.download = `slide_${String(idx + 1).padStart(2, '0')}_${(kf.label || '00-00').replace(':', '-')}.jpg`
    document.body.appendChild(link)
    link.click()
    link.remove()
  }

  const importantFactors = notesData?.notes?.important_factors || []
  const factsFallback =
    notesData?.notes?.facts_from_video ||
    notesData?.notes?.key_concepts ||
    []
  const keyframes = notesData?.keyframes || []
  const keyTerms = studyMaterials?.key_terms || []
  const flashcards = studyMaterials?.flashcards || []
  const quiz = studyMaterials?.quiz || []
  const quizScore = quiz.reduce(
    (acc, q, idx) => (quizAnswers[idx] === q.correct_index ? acc + 1 : acc),
    0,
  )

  return (
    <div className={`study-notes-panel ${compact ? 'compact' : ''}`}>
      <div className="study-notes-actions">
        <button
          type="button"
          className="btn btn-primary"
          disabled={!canGenerate || isGenerating}
          onClick={handleGenerateNotes}
        >
          <IconSparkles size={15} />
          <span>
            {isGenerating ? 'Extracting Slides & Notes...' : 'Generate Notes & Slides'}
          </span>
        </button>
        <button
          type="button"
          className="btn btn-secondary"
          disabled={!canGenerate || isGeneratingKit}
          onClick={handleGenerateStudyKit}
        >
          <IconSparkles size={15} />
          <span>
            {isGeneratingKit ? 'Building Study Kit...' : 'Study Kit (Quiz & Cards)'}
          </span>
        </button>
        <button
          type="button"
          className="btn btn-outline"
          disabled={!canGenerate || Boolean(isDownloading)}
          onClick={() => handleDownloadPdf(false)}
        >
          <IconTranscript size={15} />
          <span>{isDownloading === 'full' ? 'Exporting PDF...' : 'Download Full PDF'}</span>
        </button>
        {keyframes.length > 0 && (
          <button
            type="button"
            className="btn btn-outline"
            disabled={!canGenerate || Boolean(isDownloading)}
            onClick={() => handleDownloadPdf(true)}
          >
            <IconTranscript size={15} />
            <span>{isDownloading === 'slides' ? 'Exporting Slides...' : 'Slide Deck PDF'}</span>
          </button>
        )}
      </div>

      {error && (
        <div className="study-notes-error" role="alert">
          {error}
        </div>
      )}

      {(notesData || studyMaterials) && (
        <div className="study-subtabs" role="tablist" aria-label="Study workspace views">
          <button
            type="button"
            role="tab"
            aria-selected={activeTab === 'notes'}
            className={`study-subtab ${activeTab === 'notes' ? 'active' : ''}`}
            onClick={() => setActiveTab('notes')}
          >
            Slides &amp; Notes
          </button>
          {flashcards.length > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'flashcards'}
              className={`study-subtab ${activeTab === 'flashcards' ? 'active' : ''}`}
              onClick={() => setActiveTab('flashcards')}
            >
              Flashcards ({flashcards.length})
            </button>
          )}
          {quiz.length > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'quiz'}
              className={`study-subtab ${activeTab === 'quiz' ? 'active' : ''}`}
              onClick={() => setActiveTab('quiz')}
            >
              Practice Quiz ({quiz.length})
            </button>
          )}
          {keyTerms.length > 0 && (
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === 'glossary'}
              className={`study-subtab ${activeTab === 'glossary' ? 'active' : ''}`}
              onClick={() => setActiveTab('glossary')}
            >
              Glossary ({keyTerms.length})
            </button>
          )}
        </div>
      )}

      {!notesData && !studyMaterials ? (
        <div className="study-notes-placeholder">
          <IconSparkles size={20} />
          <p>
            {canGenerate
              ? 'Extract presentation-styled visual slides, structured important factors, concept flow diagrams, active-recall flashcards, and a practice quiz, then export everything to PDF.'
              : 'Complete video transcription first to generate visual slides, study materials, and PDF.'}
          </p>
        </div>
      ) : (
        <div className="study-notes-body">
          {activeTab === 'notes' && !notesData && (
            <div className="study-notes-placeholder">
              <p>Click Generate Notes &amp; Slides above to view extracted presentation slides and summary notes.</p>
            </div>
          )}

          {activeTab === 'notes' && notesData && (
            <>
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

              {keyframes.length > 0 && (
                <section className="notes-block">
                  <h3>Presentation Visual Slides Extracted From Video</h3>
                  <div className="keyframes-grid">
                    {keyframes.map((kf, idx) => {
                      const imgSrc = `data:image/jpeg;base64,${kf.slide_card_base64 || kf.image_base64}`
                      return (
                        <div key={idx} className="keyframe-card slide-deck-card">
                          <img
                            src={imgSrc}
                            alt={`Slide ${idx + 1} at ${kf.label}`}
                            className="slide-preview-thumb"
                            onClick={() => setLightboxIdx(idx)}
                            title="Click to enlarge slide"
                          />
                          <div className="slide-card-actions">
                            {onJumpToTimestamp ? (
                              <button
                                type="button"
                                className="keyframe-ts-btn"
                                onClick={() => onJumpToTimestamp(kf.timestamp)}
                              >
                                <IconClock size={12} />
                                <span>Jump {kf.label}</span>
                              </button>
                            ) : (
                              <span className="keyframe-ts-label">
                                <IconClock size={12} />
                                <span>{kf.label}</span>
                              </span>
                            )}
                            <button
                              type="button"
                              className="slide-save-btn"
                              onClick={() => handleSaveSingleSlide(kf, idx)}
                              title="Download this presentation slide image"
                            >
                              Save Slide
                            </button>
                          </div>
                        </div>
                      )
                    })}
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
            </>
          )}

          {activeTab === 'flashcards' && (
            <section className="notes-block">
              <h3>Active-Recall Revision Flashcards (Click to Flip)</h3>
              <div className="flashcards-grid">
                {flashcards.map((fc, idx) => {
                  const isFlipped = Boolean(flippedCards[idx])
                  return (
                    <button
                      key={idx}
                      type="button"
                      className={`flashcard-item ${isFlipped ? 'flipped' : ''}`}
                      onClick={() =>
                        setFlippedCards((prev) => ({ ...prev, [idx]: !prev[idx] }))
                      }
                    >
                      <div className="flashcard-meta">
                        <span className="flashcard-side-pill">
                          {isFlipped ? 'Answer' : `Card ${idx + 1} • Question`}
                        </span>
                        {fc.timestamp && <span className="factor-ts">{fc.timestamp}</span>}
                      </div>
                      <p className="flashcard-text">
                        {isFlipped ? fc.answer : fc.question}
                      </p>
                    </button>
                  )
                })}
              </div>
            </section>
          )}

          {activeTab === 'quiz' && (
            <section className="notes-block">
              <div className="quiz-header-row">
                <h3>Self-Test Practice Quiz</h3>
                {Object.keys(quizAnswers).length > 0 && (
                  <span className="quiz-score-badge">
                    Score: {quizScore} / {quiz.length}
                  </span>
                )}
              </div>
              <div className="quiz-list">
                {quiz.map((q, qIdx) => {
                  const picked = quizAnswers[qIdx]
                  const hasPicked = picked !== undefined
                  return (
                    <div key={qIdx} className="quiz-item">
                      <p className="quiz-question">
                        {qIdx + 1}. {q.question}
                      </p>
                      <div className="quiz-options">
                        {(q.options || []).map((opt, oIdx) => {
                          let stateClass = ''
                          if (hasPicked) {
                            if (oIdx === q.correct_index) stateClass = 'correct'
                            else if (oIdx === picked) stateClass = 'wrong'
                          }
                          return (
                            <button
                              key={oIdx}
                              type="button"
                              className={`quiz-option-btn ${stateClass}`}
                              onClick={() =>
                                setQuizAnswers((prev) => ({ ...prev, [qIdx]: oIdx }))
                              }
                            >
                              {opt}
                            </button>
                          )
                        })}
                      </div>
                      {hasPicked && q.explanation && (
                        <p className="quiz-explanation">{q.explanation}</p>
                      )}
                    </div>
                  )
                })}
              </div>
            </section>
          )}

          {activeTab === 'glossary' && (
            <section className="notes-block">
              <h3>Key Terms &amp; Study Glossary</h3>
              <ul className="factors-list">
                {keyTerms.map((kt, idx) => (
                  <li key={idx} className="factor-item">
                    <div className="factor-header">
                      <strong>{kt.term}</strong>
                    </div>
                    <p>{kt.definition}</p>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </div>
      )}

      {lightboxIdx != null && keyframes[lightboxIdx] && (
        <div
          className="slide-lightbox-backdrop"
          role="dialog"
          aria-modal="true"
          onClick={() => setLightboxIdx(null)}
        >
          <div className="slide-lightbox-card" onClick={(e) => e.stopPropagation()}>
            <div className="slide-lightbox-top">
              <span>
                Slide {lightboxIdx + 1} of {keyframes.length} ({keyframes[lightboxIdx].label})
              </span>
              <button
                type="button"
                className="slide-lightbox-close"
                onClick={() => setLightboxIdx(null)}
                aria-label="Close slide viewer"
              >
                <IconClose size={18} />
              </button>
            </div>
            <img
              src={`data:image/jpeg;base64,${
                keyframes[lightboxIdx].slide_card_base64 ||
                keyframes[lightboxIdx].image_base64
              }`}
              alt={`Enlarged slide ${lightboxIdx + 1}`}
              className="slide-lightbox-img"
            />
            <div className="slide-lightbox-controls">
              <button
                type="button"
                className="btn btn-outline"
                disabled={lightboxIdx === 0}
                onClick={() => setLightboxIdx((i) => Math.max(0, i - 1))}
              >
                Previous Slide
              </button>
              <button
                type="button"
                className="btn btn-primary"
                onClick={() =>
                  handleSaveSingleSlide(keyframes[lightboxIdx], lightboxIdx)
                }
              >
                Download Slide JPG
              </button>
              <button
                type="button"
                className="btn btn-outline"
                disabled={lightboxIdx >= keyframes.length - 1}
                onClick={() =>
                  setLightboxIdx((i) => Math.min(keyframes.length - 1, i + 1))
                }
              >
                Next Slide
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
