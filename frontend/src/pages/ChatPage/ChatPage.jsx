import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  askQuestion,
  askQuestionStream,
  getChatHistory,
  getGeneralChatHistory,
  getVideoStreamUrl,
  getVideos,
} from '../../services/api'
import EmptyState from '../../components/EmptyState/EmptyState'
import StudyNotesPanel from '../../components/StudyNotesPanel/StudyNotesPanel'
import ChatMessageRenderer from '../../components/ChatMessageRenderer/ChatMessageRenderer'
import { IconChat, IconSend, IconClock, IconVideo } from '../../components/Icons/Icons'
import './ChatPage.css'

function formatTimestamp(seconds) {
  if (seconds == null) return '00:00'
  const totalSeconds = Math.max(0, Math.floor(Number(seconds) || 0))
  const hrs = Math.floor(totalSeconds / 3600)
  const mins = Math.floor((totalSeconds % 3600) / 60)
  const secs = totalSeconds % 60
  const pad = (n) => String(n).padStart(2, '0')
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`
}

export default function ChatPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlVideoId = searchParams.get('videoId') || ''
  const videoRef = useRef(null)
  const messagesEndRef = useRef(null)

  const [mode, setMode] = useState(urlVideoId ? 'video' : 'auto')
  const [videos, setVideos] = useState([])
  const [selectedVideoId, setSelectedVideoId] = useState(urlVideoId)
  const [message, setMessage] = useState('')
  const [messages, setMessages] = useState([])
  const [sources, setSources] = useState([])
  const [isLoadingHistory, setIsLoadingHistory] = useState(false)
  const [isAsking, setIsAsking] = useState(false)
  const [errorMessage, setErrorMessage] = useState('')
  const [activeTimestamp, setActiveTimestamp] = useState(null)
  const [sideTab, setSideTab] = useState('sources')

  useEffect(() => {
    let active = true
    const loadVideos = async () => {
      try {
        const data = await getVideos()
        const list = data.videos || []
        if (!active) return
        setVideos(list)
        if (!urlVideoId && list.length > 0) {
          const completed =
            list.find((v) => v.processing_status === 'Completed') || null
          if (completed) {
            setSelectedVideoId(completed.id)
          }
        }
      } catch {
        if (active) {
          setErrorMessage('Unable to load videos. General AI chat still works if Ollama is running.')
        }
      }
    }
    loadVideos()
    return () => {
      active = false
    }
  }, [urlVideoId])

  useEffect(() => {
    let active = true
    const loadHistory = async () => {
      if (mode === 'video' && !selectedVideoId) {
        setMessages([])
        setSources([])
        return
      }

      setIsLoadingHistory(true)
      setErrorMessage('')
      try {
        const data =
          mode === 'general' || !selectedVideoId
            ? await getGeneralChatHistory()
            : await getChatHistory(selectedVideoId)
        if (!active) return
        const loadedMessages = data.messages || []
        setMessages(loadedMessages)

        if (mode !== 'general' && selectedVideoId) {
          const lastAssistantWithSources = [...loadedMessages]
            .reverse()
            .find((m) => m.role === 'assistant' && m.sources?.length > 0)
          setSources(lastAssistantWithSources ? lastAssistantWithSources.sources : [])
        } else {
          setSources([])
        }
      } catch {
        if (active) {
          setMessages([])
          setSources([])
        }
      } finally {
        if (active) {
          setIsLoadingHistory(false)
        }
      }
    }

    loadHistory()
    return () => {
      active = false
    }
  }, [mode, selectedVideoId])

  useEffect(() => {
    messagesEndRef.current?.scrollIntoView({ behavior: 'smooth' })
  }, [messages, isAsking])

  const selectedVideo = videos.find((v) => v.id === selectedVideoId)
  const isVideoReady = selectedVideo?.processing_status === 'Completed'
  const canAsk =
    mode === 'general' ||
    mode === 'auto' ||
    (mode === 'video' && Boolean(selectedVideoId) && isVideoReady)

  const handleModeChange = (nextMode) => {
    if (isAsking || nextMode === mode) return
    setMode(nextMode)
    setErrorMessage('')
  }

  const handleVideoChange = (e) => {
    const nextId = e.target.value
    setSelectedVideoId(nextId)
    setActiveTimestamp(null)
    setErrorMessage('')
    if (nextId) {
      setSearchParams({ videoId: nextId })
    } else {
      setSearchParams({})
    }
  }

  const handleJumpToTimestamp = (startTime) => {
    const player = videoRef.current
    if (!player || startTime == null) return
    const targetTime = Math.max(0, Number(startTime) || 0)
    setActiveTimestamp(targetTime)

    const seekAndPlay = () => {
      player.currentTime = targetTime
      player.play().catch(() => {})
    }

    if (player.readyState >= 1) {
      seekAndPlay()
    } else {
      player.addEventListener('loadedmetadata', seekAndPlay, { once: true })
    }
  }

  const sendMessage = async () => {
    const trimmed = message.trim()
    if (!trimmed || !canAsk || isAsking) return

    setErrorMessage('')
    const userMsg = {
      id: `u_${Date.now()}`,
      role: 'user',
      mode,
      content: trimmed,
      sources: [],
    }
    const assistantId = `a_${Date.now()}`
    const initialAssistantMsg = {
      id: assistantId,
      role: 'assistant',
      mode: mode === 'general' ? 'general' : 'video',
      content: '',
      sources: [],
      isStreaming: true,
    }

    setMessages((prev) => [...prev, userMsg, initialAssistantMsg])
    setMessage('')
    setIsAsking(true)

    const payload =
      mode === 'general'
        ? { mode: 'general', question: trimmed }
        : {
            mode,
            video_id: selectedVideoId || null,
            question: trimmed,
          }

    const updateAssistant = (updater) => {
      setMessages((prev) =>
        prev.map((m) => (m.id === assistantId ? updater(m) : m)),
      )
    }

    try {
      await askQuestionStream(payload, {
        onMeta: (meta) => {
          const nextMode = meta.mode || mode
          const nextSources = nextMode === 'video' ? meta.sources || [] : []
          updateAssistant((m) => ({
            ...m,
            mode: nextMode,
            sources: nextSources,
          }))
          setSources(nextSources)
        },
        onToken: (tokenText) => {
          updateAssistant((m) => ({
            ...m,
            content: m.content + tokenText,
          }))
        },
        onReset: (resetData) => {
          const nextMode = resetData.mode || 'general'
          updateAssistant((m) => ({
            ...m,
            mode: nextMode,
            content: '',
            sources: [],
          }))
          setSources([])
        },
        onReplace: (replaceData) => {
          const nextMode = replaceData.mode || 'video'
          const nextSources = nextMode === 'video' ? replaceData.sources || [] : []
          updateAssistant((m) => ({
            ...m,
            mode: nextMode,
            content: replaceData.answer || '',
            sources: nextSources,
          }))
          setSources(nextSources)
        },
        onDone: (doneData) => {
          const nextMode = doneData.mode || mode
          const nextSources = nextMode === 'video' ? doneData.sources || [] : []
          updateAssistant((m) => ({
            ...m,
            mode: nextMode,
            content: doneData.answer ?? m.content,
            sources: nextSources,
            isStreaming: false,
          }))
          setSources(nextSources)
        },
      })
    } catch (err) {
      if (err?.status === 404) {
        try {
          const data = await askQuestion(payload)
          const nextMode = data.mode || mode
          const nextSources = nextMode === 'video' ? data.sources || [] : []
          updateAssistant((m) => ({
            ...m,
            mode: nextMode,
            content: data.answer,
            sources: nextSources,
            isStreaming: false,
          }))
          setSources(nextSources)
          return
        } catch (fallbackErr) {
          const detail =
            fallbackErr.response?.data?.detail ||
            'Failed to generate an answer. Ensure the FastAPI backend and Ollama are running.'
          setMessages((prev) => prev.filter((m) => m.id !== assistantId))
          setErrorMessage(detail)
          return
        }
      }

      const detail =
        err.response?.data?.detail ||
        err.message ||
        'Failed to generate an answer. Ensure the FastAPI backend and Ollama are running.'
      setMessages((prev) =>
        prev.filter((m) => m.id !== assistantId || m.content.trim().length > 0).map((m) =>
          m.id === assistantId ? { ...m, isStreaming: false } : m,
        ),
      )
      setErrorMessage(detail)
    } finally {
      setIsAsking(false)
    }
  }

  const handleSubmit = (e) => {
    e.preventDefault()
    sendMessage()
  }

  const handleKeyDown = (e) => {
    if (e.key === 'Enter' && !e.shiftKey) {
      e.preventDefault()
      sendMessage()
    }
  }

  return (
    <div className="chat-page">
      <div className="page-header">
        <h1 className="page-title">AI Chat</h1>
        <p className="page-subtitle">
          Ask greetings, general educational questions (Java, Python, DBMS, AI), or video-grounded questions with clickable timestamps.
        </p>
      </div>

      <div className="chat-layout">
        <section className="card chat-main-panel">
          <div className="chat-controls-bar">
            <div className="chat-mode-tabs" role="tablist" aria-label="Chat mode">
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'auto'}
                className={`mode-tab ${mode === 'auto' ? 'active' : ''}`}
                onClick={() => handleModeChange('auto')}
                disabled={isAsking}
              >
                Smart Assistant
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'video'}
                className={`mode-tab ${mode === 'video' ? 'active' : ''}`}
                onClick={() => handleModeChange('video')}
                disabled={isAsking}
              >
                Video-Based RAG
              </button>
              <button
                type="button"
                role="tab"
                aria-selected={mode === 'general'}
                className={`mode-tab ${mode === 'general' ? 'active' : ''}`}
                onClick={() => handleModeChange('general')}
                disabled={isAsking}
              >
                General AI
              </button>
            </div>

            {mode !== 'general' && (
              <div className="chat-video-picker">
                <label htmlFor="chat-video-picker">Lecture:</label>
                <select
                  id="chat-video-picker"
                  value={selectedVideoId}
                  onChange={handleVideoChange}
                  disabled={isAsking}
                >
                  <option value="">No video selected (General Chat)</option>
                  {videos.map((v) => (
                    <option key={v.id} value={v.id}>
                      {v.title} ({v.processing_status})
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>

          {mode === 'video' && selectedVideo && !isVideoReady && (
            <div className="chat-notice" role="status">
              Video-based Q&amp;A is disabled while &ldquo;{selectedVideo.title}&rdquo; is{' '}
              <strong>{selectedVideo.processing_status}</strong>. Wait until processing reaches{' '}
              <strong>Completed</strong>, or switch to <strong>Smart Assistant</strong> / <strong>General AI</strong>.
            </div>
          )}

          <div className="chat-messages-area">
            {isLoadingHistory ? (
              <EmptyState
                icon={IconChat}
                title="Loading conversation..."
                description="Fetching previous questions and answers."
              />
            ) : messages.length === 0 ? (
              <EmptyState
                icon={IconChat}
                title="Start a conversation"
                description="Say Hi, ask a general or multi-part educational question (Java, Python, DBMS, AI), or select a Completed video for lecture-grounded answers."
              />
            ) : (
              <div className="chat-messages-list">
                {messages.map((item) => (
                  <div
                    key={item.id}
                    className={`chat-bubble ${item.role}${
                      item.isStreaming && !item.content ? ' chat-loading-bubble' : ''
                    }`}
                  >
                    {item.role === 'assistant' && (
                      <span
                        className={
                          item.mode === 'video'
                            ? 'video-rag-badge'
                            : 'general-ai-badge'
                        }
                      >
                        {item.mode === 'video'
                          ? 'Video RAG Answer'
                          : 'General AI Answer'}
                      </span>
                    )}
                    {item.role === 'assistant' ? (
                      item.isStreaming && !item.content ? (
                        <p>Generating response...</p>
                      ) : (
                        <ChatMessageRenderer
                          content={item.content}
                          isStreaming={Boolean(item.isStreaming)}
                          onJumpToTimestamp={
                            item.mode === 'video' ? handleJumpToTimestamp : null
                          }
                        />
                      )
                    ) : (
                      <p>{item.content}</p>
                    )}
                    {item.role === 'assistant' &&
                      item.mode === 'video' &&
                      item.sources?.length > 0 && (
                        <div className="bubble-sources-inline">
                          {item.sources.map((src, idx) => (
                            <button
                              key={src.chunk_id || idx}
                              type="button"
                              className="timestamp-jump-chip"
                              onClick={() => handleJumpToTimestamp(src.start_time)}
                              title="Jump to this timestamp in the video player"
                            >
                              <IconClock size={12} />
                              <span>
                                {src.video_title} • {formatTimestamp(src.start_time)} -{' '}
                                {formatTimestamp(src.end_time)}
                              </span>
                            </button>
                          ))}
                        </div>
                      )}
                  </div>
                ))}
                <div ref={messagesEndRef} />
              </div>
            )}
          </div>

          {errorMessage && (
            <div className="chat-notice chat-error" role="alert">
              {errorMessage}
            </div>
          )}

          <form className="chat-input-bar" onSubmit={handleSubmit}>
            <textarea
              rows={2}
              placeholder={
                mode === 'video' && !isVideoReady
                  ? 'Select a Completed video, or switch to Smart Assistant / General AI...'
                  : 'Ask anything (Hi, Java/Python/DBMS/AI, multi-part questions, or lecture questions)...'
              }
              value={message}
              onChange={(e) => setMessage(e.target.value)}
              onKeyDown={handleKeyDown}
              disabled={isAsking || !canAsk}
              aria-label="Question input"
            />
            <button
              type="submit"
              className="btn btn-primary"
              disabled={!message.trim() || !canAsk || isAsking}
            >
              <IconSend size={16} />
              <span>{isAsking ? 'Thinking...' : 'Send'}</span>
            </button>
          </form>
        </section>

        <aside className="chat-side-column">
          {mode !== 'general' && selectedVideoId && (
            <div className="card chat-player-card">
              <div className="player-card-header">
                <h2>Lecture Player</h2>
                <p>
                  {activeTimestamp != null
                    ? `Jumped to ${formatTimestamp(activeTimestamp)}`
                    : 'Click any source timestamp to jump directly'}
                </p>
              </div>
              <video
                ref={videoRef}
                key={selectedVideoId}
                src={getVideoStreamUrl(selectedVideo || selectedVideoId)}
                controls
                playsInline
                preload="metadata"
                className="lecture-video-player"
              />
            </div>
          )}

          <div className="card chat-sources-panel">
            <div className="sources-header">
              <div className="side-tabs-row" role="tablist" aria-label="Lecture side panel">
                <button
                  type="button"
                  role="tab"
                  aria-selected={sideTab === 'sources'}
                  className={`side-tab-btn ${sideTab === 'sources' ? 'active' : ''}`}
                  onClick={() => setSideTab('sources')}
                >
                  Sources &amp; Timestamps
                </button>
                <button
                  type="button"
                  role="tab"
                  aria-selected={sideTab === 'notes'}
                  className={`side-tab-btn ${sideTab === 'notes' ? 'active' : ''}`}
                  onClick={() => setSideTab('notes')}
                >
                  PDF Notes &amp; Slides
                </button>
              </div>
              <p>
                {sideTab === 'notes'
                  ? 'Generate AI study notes, slide keyframes, and concept diagrams'
                  : mode === 'general' || !selectedVideoId
                    ? 'General AI mode does not use video sources'
                    : 'Referenced lecture segments for video-grounded answers'}
              </p>
            </div>

            {sideTab === 'notes' ? (
              <StudyNotesPanel
                videoId={selectedVideoId}
                videoTitle={selectedVideo?.title}
                canGenerate={Boolean(selectedVideoId) && (isVideoReady || selectedVideo?.processing_status === 'Transcription Completed' || selectedVideo?.processing_status === 'Chunking completed' || selectedVideo?.processing_status === 'Embeddings generated')}
                onJumpToTimestamp={handleJumpToTimestamp}
                compact
              />
            ) : mode === 'general' || !selectedVideoId ? (
              <div className="sources-empty">
                <IconChat size={22} />
                <p>
                  General AI answers are generated directly by the LLM without
                  referencing any uploaded video.
                </p>
              </div>
            ) : sources.length === 0 ? (
              <div className="sources-empty">
                <IconClock size={22} />
                <p>
                  No video sources for the current answer. Citations with video titles and
                  clickable timestamps will appear here for video-grounded answers.
                </p>
              </div>
            ) : (
              <ul className="sources-list">
                {sources.map((src, idx) => (
                  <li key={src.chunk_id || idx} className="source-item">
                    <div className="source-title">
                      <IconVideo size={15} />
                      <span>{src.video_title}</span>
                    </div>
                    <button
                      type="button"
                      className="source-timestamp source-timestamp-btn"
                      onClick={() => handleJumpToTimestamp(src.start_time)}
                      title="Jump to this timestamp in the video player"
                    >
                      <IconClock size={12} />
                      <span>
                        {formatTimestamp(src.start_time)} - {formatTimestamp(src.end_time)}
                        {src.relevance_pct ? ` • ${src.relevance_pct}% match` : ''}
                      </span>
                    </button>
                    <p className="source-excerpt">{src.text}</p>
                  </li>
                ))}
              </ul>
            )}
          </div>
        </aside>
      </div>
    </div>
  )
}
