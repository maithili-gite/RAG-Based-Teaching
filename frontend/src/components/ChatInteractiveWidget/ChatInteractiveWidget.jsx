import { useMemo, useState } from 'react'
import { IconClock } from '../Icons/Icons'
import './ChatInteractiveWidget.css'

function parseTsSeconds(ts) {
  const parts = String(ts || '').trim().split(':')
  if (parts.length === 2) return Number(parts[0]) * 60 + Number(parts[1])
  if (parts.length === 3) return Number(parts[0]) * 3600 + Number(parts[1]) * 60 + Number(parts[2])
  return null
}

function QuizWidget({ widget, onJumpToTimestamp, onTriggerPrompt, onPostResult }) {
  const questions = widget.questions || []
  const [answers, setAnswers] = useState({})
  const letters = ['A', 'B', 'C', 'D']

  const answeredCount = Object.keys(answers).length
  const score = questions.reduce(
    (acc, q, idx) => (answers[idx] === q.correct_index ? acc + 1 : acc),
    0,
  )
  const isComplete = questions.length > 0 && answeredCount === questions.length
  const pct = questions.length > 0 ? Math.round((score / questions.length) * 100) : 0

  return (
    <div className="ciw-card">
      <div className="ciw-header">
        <div>
          <span className="ciw-kicker">Interactive MCQ Quiz</span>
          <h4>{widget.title}</h4>
        </div>
        <span className="ciw-score-pill">
          Score: {score} / {questions.length}
        </span>
      </div>

      <div className="ciw-progress-bar">
        <div
          className="ciw-progress-fill"
          style={{ width: `${questions.length ? (answeredCount / questions.length) * 100 : 0}%` }}
        />
      </div>

      <div className="ciw-list">
        {questions.map((q, qIdx) => {
          const picked = answers[qIdx]
          const hasPicked = picked !== undefined
          const tsSec = parseTsSeconds(q.timestamp)
          return (
            <div key={qIdx} className="ciw-question-card">
              <div className="ciw-q-top">
                <p className="ciw-q-text">
                  {qIdx + 1}. {q.question}
                </p>
                {q.timestamp && onJumpToTimestamp && tsSec != null && !Number.isNaN(tsSec) && (
                  <button
                    type="button"
                    className="ciw-ts-btn"
                    onClick={() => onJumpToTimestamp(tsSec)}
                  >
                    <IconClock size={11} />
                    <span>{q.timestamp}</span>
                  </button>
                )}
              </div>

              <div className="ciw-options-grid">
                {(q.options || []).map((opt, oIdx) => {
                  let cls = 'ciw-option-btn'
                  if (hasPicked) {
                    if (oIdx === q.correct_index) cls += ' correct'
                    else if (oIdx === picked) cls += ' wrong'
                  }
                  return (
                    <button
                      key={oIdx}
                      type="button"
                      className={cls}
                      disabled={hasPicked}
                      onClick={() => setAnswers((prev) => ({ ...prev, [qIdx]: oIdx }))}
                    >
                      <span className="ciw-opt-letter">{letters[oIdx] || oIdx + 1}</span>
                      <span>{opt}</span>
                    </button>
                  )
                })}
              </div>

              {hasPicked && (
                <div
                  className={`ciw-feedback ${
                    picked === q.correct_index ? 'correct' : 'wrong'
                  }`}
                >
                  <strong>
                    {picked === q.correct_index ? 'Correct!' : `Incorrect — Answer is ${letters[q.correct_index]}`}
                  </strong>
                  {q.explanation ? ` — ${q.explanation}` : ''}
                </div>
              )}
            </div>
          )
        })}
      </div>

      {isComplete && (
        <div className="ciw-result-banner">
          <div>
            <strong>Quiz Complete: {score} / {questions.length} ({pct}%)</strong>
            <p>
              {pct >= 80
                ? 'Awesome mastery! Ready for the next round or a Match Game.'
                : 'Good effort! Review explanations above or retry a fresh quiz.'}
            </p>
          </div>
          <div className="ciw-result-actions">
            {onPostResult && (
              <button
                type="button"
                className="ciw-action-btn primary"
                onClick={() =>
                  onPostResult(
                    `MCQ Quiz Result (${widget.title}): Scored ${score}/${questions.length} (${pct}%). Explain the concepts I should revise.`,
                  )
                }
              >
                Review Result in Chat
              </button>
            )}
            <button
              type="button"
              className="ciw-action-btn"
              onClick={() => setAnswers({})}
            >
              Reset Quiz
            </button>
            {onTriggerPrompt && (
              <button
                type="button"
                className="ciw-action-btn"
                onClick={() => onTriggerPrompt('Ask me new MCQ questions on this topic')}
              >
                Next Round
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function FlashcardsWidget({ widget, onJumpToTimestamp }) {
  const cards = widget.cards || []
  const [idx, setIdx] = useState(0)
  const [flipped, setFlipped] = useState(false)
  const [mastered, setMastered] = useState({})

  const current = cards[idx]
  if (!current) return null

  const masteredCount = Object.values(mastered).filter(Boolean).length
  const tsSec = parseTsSeconds(current.timestamp)

  const goCard = (nextIdx) => {
    setIdx(nextIdx)
    setFlipped(false)
  }

  return (
    <div className="ciw-card">
      <div className="ciw-header">
        <div>
          <span className="ciw-kicker">Interactive Flashcards</span>
          <h4>{widget.title}</h4>
        </div>
        <span className="ciw-score-pill">
          Mastered: {masteredCount} / {cards.length}
        </span>
      </div>

      <button
        type="button"
        className={`ciw-flashcard-stage ${flipped ? 'flipped' : ''}`}
        onClick={() => setFlipped((v) => !v)}
      >
        <div className="ciw-flashcard-top">
          <span className="ciw-fc-badge">
            {flipped ? 'ANSWER' : `CARD ${idx + 1} OF ${cards.length} • QUESTION`}
          </span>
          {current.timestamp && (
            <span className="ciw-fc-ts">{current.timestamp}</span>
          )}
        </div>
        <p className="ciw-flashcard-body">
          {flipped ? current.back : current.front}
        </p>
        <span className="ciw-fc-hint">Click card to flip</span>
      </button>

      <div className="ciw-fc-controls">
        <button
          type="button"
          className="ciw-action-btn"
          disabled={idx === 0}
          onClick={() => goCard(Math.max(0, idx - 1))}
        >
          Prev
        </button>

        <div className="ciw-fc-mark-row">
          <button
            type="button"
            className="ciw-action-btn"
            onClick={() => {
              setMastered((p) => ({ ...p, [idx]: false }))
              if (idx < cards.length - 1) goCard(idx + 1)
            }}
          >
            Review Again
          </button>
          <button
            type="button"
            className="ciw-action-btn primary"
            onClick={() => {
              setMastered((p) => ({ ...p, [idx]: true }))
              if (idx < cards.length - 1) goCard(idx + 1)
            }}
          >
            Got It!
          </button>
          {current.timestamp && onJumpToTimestamp && tsSec != null && !Number.isNaN(tsSec) && (
            <button
              type="button"
              className="ciw-ts-btn"
              onClick={() => onJumpToTimestamp(tsSec)}
            >
              <IconClock size={11} />
              <span>{current.timestamp}</span>
            </button>
          )}
        </div>

        <button
          type="button"
          className="ciw-action-btn"
          disabled={idx >= cards.length - 1}
          onClick={() => goCard(Math.min(cards.length - 1, idx + 1))}
        >
          Next
        </button>
      </div>
    </div>
  )
}

function MatchGameWidget({ widget, onPostResult, onTriggerPrompt }) {
  const pairs = widget.pairs || []
  const [seed, setSeed] = useState(0)
  const [selectedTerm, setSelectedTerm] = useState(null)
  const [matchedIds, setMatchedIds] = useState([])
  const [wrongFlash, setWrongFlash] = useState(null)
  const [attempts, setAttempts] = useState(0)
  const [streak, setStreak] = useState(0)
  const [score, setScore] = useState(0)

  const shuffledMatches = useMemo(() => {
    const arr = [...pairs]
    for (let i = arr.length - 1; i > 0; i--) {
      const j = (i * 7 + 3 + seed * 5) % (i + 1)
      ;[arr[i], arr[j]] = [arr[j], arr[i]]
    }
    return arr
  }, [pairs, seed])

  const isComplete = pairs.length > 0 && matchedIds.length === pairs.length
  const accuracy = attempts > 0 ? Math.round((pairs.length / attempts) * 100) : 100

  const handleMatchClick = (targetPairId) => {
    if (!selectedTerm || matchedIds.includes(targetPairId)) return
    setAttempts((a) => a + 1)
    if (selectedTerm === targetPairId) {
      setMatchedIds((prev) => [...prev, targetPairId])
      setStreak((s) => s + 1)
      setScore((pts) => pts + 100 + streak * 25)
      setSelectedTerm(null)
    } else {
      setStreak(0)
      setWrongFlash({ term: selectedTerm, match: targetPairId })
      setTimeout(() => setWrongFlash(null), 550)
      setSelectedTerm(null)
    }
  }

  const resetGame = () => {
    setSelectedTerm(null)
    setMatchedIds([])
    setAttempts(0)
    setStreak(0)
    setScore(0)
    setSeed((s) => s + 1)
  }

  return (
    <div className="ciw-card">
      <div className="ciw-header">
        <div>
          <span className="ciw-kicker">Interactive Match Game</span>
          <h4>{widget.title}</h4>
        </div>
        <div className="ciw-game-stats">
          <span className="ciw-score-pill">{score} pts</span>
          <span className="ciw-streak-pill">Streak {streak}x</span>
        </div>
      </div>

      <div className="ciw-match-board">
        <div className="ciw-match-col">
          {pairs.map((p) => {
            const done = matchedIds.includes(p.id)
            const active = selectedTerm === p.id
            const isWrong = wrongFlash?.term === p.id
            return (
              <button
                key={p.id}
                type="button"
                disabled={done}
                className={`ciw-match-tile term ${done ? 'matched' : ''} ${active ? 'selected' : ''} ${isWrong ? 'wrong' : ''}`}
                onClick={() => setSelectedTerm(p.id)}
              >
                {p.term}
              </button>
            )
          })}
        </div>
        <div className="ciw-match-col">
          {shuffledMatches.map((p) => {
            const done = matchedIds.includes(p.id)
            const isWrong = wrongFlash?.match === p.id
            return (
              <button
                key={p.id}
                type="button"
                disabled={done}
                className={`ciw-match-tile def ${done ? 'matched' : ''} ${isWrong ? 'wrong' : ''}`}
                onClick={() => handleMatchClick(p.id)}
              >
                {p.match}
              </button>
            )
          })}
        </div>
      </div>

      {isComplete && (
        <div className="ciw-result-banner">
          <div>
            <strong>All {pairs.length} Pairs Matched! Score: {score} pts ({accuracy}% accuracy)</strong>
            <p>Play another round or share your score in chat to keep practicing.</p>
          </div>
          <div className="ciw-result-actions">
            {onPostResult && (
              <button
                type="button"
                className="ciw-action-btn primary"
                onClick={() =>
                  onPostResult(
                    `Match Game Result (${widget.title}): Matched all ${pairs.length} pairs with ${score} pts and ${accuracy}% accuracy! Give me a harder challenge.`,
                  )
                }
              >
                Post Score to Chat
              </button>
            )}
            <button type="button" className="ciw-action-btn" onClick={resetGame}>
              Play Again
            </button>
            {onTriggerPrompt && (
              <button
                type="button"
                className="ciw-action-btn"
                onClick={() => onTriggerPrompt('Play True or False game on this topic')}
              >
                Try True/False Game
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function TrueFalseGameWidget({ widget, onJumpToTimestamp, onPostResult, onTriggerPrompt }) {
  const rounds = widget.rounds || []
  const [picks, setPicks] = useState({})

  const answered = Object.keys(picks).length
  const correctCount = rounds.reduce(
    (acc, r, idx) => (picks[idx] === r.is_true ? acc + 1 : acc),
    0,
  )
  const score = correctCount * 100
  const isComplete = rounds.length > 0 && answered === rounds.length

  return (
    <div className="ciw-card">
      <div className="ciw-header">
        <div>
          <span className="ciw-kicker">True or False Lightning Game</span>
          <h4>{widget.title}</h4>
        </div>
        <span className="ciw-score-pill">
          {score} pts ({correctCount}/{rounds.length})
        </span>
      </div>

      <div className="ciw-list">
        {rounds.map((r, idx) => {
          const picked = picks[idx]
          const hasPicked = picked !== undefined
          const tsSec = parseTsSeconds(r.timestamp)
          return (
            <div key={idx} className="ciw-question-card">
              <div className="ciw-q-top">
                <p className="ciw-q-text">
                  {idx + 1}. {r.statement}
                </p>
                {r.timestamp && onJumpToTimestamp && tsSec != null && !Number.isNaN(tsSec) && (
                  <button
                    type="button"
                    className="ciw-ts-btn"
                    onClick={() => onJumpToTimestamp(tsSec)}
                  >
                    <IconClock size={11} />
                    <span>{r.timestamp}</span>
                  </button>
                )}
              </div>

              <div className="ciw-tf-row">
                {[true, false].map((val) => {
                  let cls = 'ciw-tf-btn'
                  if (hasPicked) {
                    if (val === r.is_true) cls += ' correct'
                    else if (val === picked) cls += ' wrong'
                  }
                  return (
                    <button
                      key={String(val)}
                      type="button"
                      disabled={hasPicked}
                      className={cls}
                      onClick={() => setPicks((prev) => ({ ...prev, [idx]: val }))}
                    >
                      {val ? 'TRUE' : 'FALSE'}
                    </button>
                  )
                })}
              </div>

              {hasPicked && (
                <div className={`ciw-feedback ${picked === r.is_true ? 'correct' : 'wrong'}`}>
                  <strong>{picked === r.is_true ? 'Correct! +100 pts' : `Answer: ${r.is_true ? 'TRUE' : 'FALSE'}`}</strong>
                  {r.explanation ? ` — ${r.explanation}` : ''}
                </div>
              )}
            </div>
          )
        })}
      </div>

      {isComplete && (
        <div className="ciw-result-banner">
          <div>
            <strong>Game Over: {correctCount} / {rounds.length} Correct • {score} pts!</strong>
            <p>Want to replay or switch to Match Pairs / MCQ mode?</p>
          </div>
          <div className="ciw-result-actions">
            {onPostResult && (
              <button
                type="button"
                className="ciw-action-btn primary"
                onClick={() =>
                  onPostResult(
                    `True/False Game Result (${widget.title}): Scored ${correctCount}/${rounds.length} (${score} pts)!`,
                  )
                }
              >
                Post Score to Chat
              </button>
            )}
            <button type="button" className="ciw-action-btn" onClick={() => setPicks({})}>
              Play Again
            </button>
            {onTriggerPrompt && (
              <button
                type="button"
                className="ciw-action-btn"
                onClick={() => onTriggerPrompt('Play Match Game on this topic')}
              >
                Play Match Game
              </button>
            )}
          </div>
        </div>
      )}
    </div>
  )
}

function SlidesPackWidget({ widget, onJumpToTimestamp }) {
  const frames = widget.keyframes || []
  return (
    <div className="ciw-card">
      <div className="ciw-header">
        <div>
          <span className="ciw-kicker">Visual Slides &amp; Diagram</span>
          <h4>{widget.title}</h4>
        </div>
      </div>

      {widget.diagram_image_base64 && (
        <div className="ciw-diagram-box">
          <img
            src={`data:image/png;base64,${widget.diagram_image_base64}`}
            alt={widget.diagram_title || 'Lecture Concept Diagram'}
          />
        </div>
      )}

      {frames.length > 0 && (
        <div className="ciw-slides-grid">
          {frames.map((kf, idx) => (
            <div key={idx} className="ciw-slide-card">
              <img
                src={`data:image/jpeg;base64,${kf.slide_card_base64 || kf.image_base64}`}
                alt={`Slide ${idx + 1} at ${kf.label}`}
              />
              <div className="ciw-slide-foot">
                {onJumpToTimestamp && (
                  <button
                    type="button"
                    className="ciw-ts-btn"
                    onClick={() => onJumpToTimestamp(kf.timestamp)}
                  >
                    <IconClock size={11} />
                    <span>Jump {kf.label}</span>
                  </button>
                )}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  )
}

export default function ChatInteractiveWidget({
  widget,
  onJumpToTimestamp = null,
  onTriggerPrompt = null,
  onPostResult = null,
}) {
  if (!widget || !widget.type) return null

  if (widget.type === 'quiz') {
    return (
      <QuizWidget
        widget={widget}
        onJumpToTimestamp={onJumpToTimestamp}
        onTriggerPrompt={onTriggerPrompt}
        onPostResult={onPostResult}
      />
    )
  }
  if (widget.type === 'flashcards') {
    return (
      <FlashcardsWidget
        widget={widget}
        onJumpToTimestamp={onJumpToTimestamp}
      />
    )
  }
  if (widget.type === 'match_game') {
    return (
      <MatchGameWidget
        widget={widget}
        onPostResult={onPostResult}
        onTriggerPrompt={onTriggerPrompt}
      />
    )
  }
  if (widget.type === 'true_false') {
    return (
      <TrueFalseGameWidget
        widget={widget}
        onJumpToTimestamp={onJumpToTimestamp}
        onPostResult={onPostResult}
        onTriggerPrompt={onTriggerPrompt}
      />
    )
  }
  if (widget.type === 'slides_pack') {
    return (
      <SlidesPackWidget
        widget={widget}
        onJumpToTimestamp={onJumpToTimestamp}
      />
    )
  }

  return null
}
