import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import {
  askQuestion,
  askQuestionStream,
  deleteChatReference,
  downloadTopicPdf,
  getChatHistory,
  getChatReferences,
  getGeneralChatHistory,
  getVideoStreamUrl,
  getVideos,
  uploadChatReferences,
} from '../../services/api'
import EmptyState from '../../components/EmptyState/EmptyState'
import StudyNotesPanel from '../../components/StudyNotesPanel/StudyNotesPanel'
import ChatMessageRenderer from '../../components/ChatMessageRenderer/ChatMessageRenderer'
import ChatInteractiveWidget from '../../components/ChatInteractiveWidget/ChatInteractiveWidget'
import { IconChat, IconSend, IconClock, IconVideo, IconTranscript } from '../../components/Icons/Icons'
import './ChatPage.css'

function triggerBlobDownload(blob, filename) {
  const url = window.URL.createObjectURL(blob)
  const link = document.createElement('a')
  link.href = url
  link.download = filename
  document.body.appendChild(link)
  link.click()
  link.remove()
  window.URL.revokeObjectURL(url)
}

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
  const refInputRef = useRef(null)

  const [mode, setMode] = useState(urlVideoId ? 'video' : 'auto')
  const [videos, setVideos] = useState([])
  const [selectedVideoId, setSelectedVideoId] = useState(urlVideoId)
  const [message, setMessage] = useState('')
  const [messages, setMessages] = useState([])
  const [sources, setSources] = useState([])
  const [references, setReferences] = useState([])
  const [selectedRefIds, setSelectedRefIds] = useState([])
  const [isUploadingRef, setIsUploadingRef] = useState(false)
  const [showTopicPdfBar, setShowTopicPdfBar] = useState(false)
  const [topicPdfQuery, setTopicPdfQuery] = useState('')
  const [downloadingPdfKey, setDownloadingPdfKey] = useState('')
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
    let active = true
    const loadRefs = async () => {
      try {
        const data = await getChatReferences(mode === 'general' ? null : selectedVideoId || null)
        if (!active) return
        const list = data.references || []
        setReferences(list)
        setSelectedRefIds((prev) => prev.filter((id) => list.some((r) => r.id === id)))
      } catch {
        // Non-blocking
      }
    }
    loadRefs()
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

  const handleAttachFiles = async (e) => {
    const fileList = Array.from(e.target.files || [])
    e.target.value = ''
    if (fileList.length === 0) return

    setIsUploadingRef(true)
    setErrorMessage('')
    try {
      const data = await uploadChatReferences(
        fileList,
        mode === 'general' ? null : selectedVideoId || null,
      )
      const uploaded = data.references || []
      setReferences((prev) => [...uploaded, ...prev])
      setSelectedRefIds((prev) => [
        ...new Set([...prev, ...uploaded.map((r) => r.id)]),
      ])
    } catch (err) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to upload attached reference file.',
      )
    } finally {
      setIsUploadingRef(false)
    }
  }

  const handleToggleRef = (refId) => {
    setSelectedRefIds((prev) =>
      prev.includes(refId) ? prev.filter((id) => id !== refId) : [...prev, refId],
    )
  }

  const handleDeleteRef = async (refId, e) => {
    e.stopPropagation()
    try {
      await deleteChatReference(refId)
      setReferences((prev) => prev.filter((r) => r.id !== refId))
      setSelectedRefIds((prev) => prev.filter((id) => id !== refId))
    } catch {
      setErrorMessage('Could not remove attached reference.')
    }
  }

  const handleExportTopicPdf = async ({
    topic,
    videoId,
    referenceIds,
    sourceText = '',
    key = 'manual',
  }) => {
    const cleanTopic = (topic || '').trim()
    if (!cleanTopic) return
    setDownloadingPdfKey(key)
    setErrorMessage('')
    try {
      const blob = await downloadTopicPdf({
        topic: cleanTopic,
        video_id: videoId ?? (mode === 'general' ? null : selectedVideoId || null),
        reference_ids: referenceIds ?? selectedRefIds,
        source_text: sourceText,
        include_keyframes: true,
      })
      const safeName =
        cleanTopic
          .replace(/[^a-zA-Z0-9_-]+/g, '_')
          .replace(/^_+|_+$/g, '')
          .slice(0, 50) || 'topic'
      triggerBlobDownload(blob, `${safeName}_notes.pdf`)
      setShowTopicPdfBar(false)
      setTopicPdfQuery('')
    } catch (err) {
      setErrorMessage(
        err.response?.data?.detail || 'Failed to extract Topic PDF.',
      )
    } finally {
      setDownloadingPdfKey('')
    }
  }

  const sendMessage = async (overrideQuestion = null) => {
    const trimmed = (
      typeof overrideQuestion === 'string' ? overrideQuestion : message
    ).trim()
    if (!trimmed || !canAsk || isAsking) return

    setErrorMessage('')
    const activeAttachments = references.filter((r) => selectedRefIds.includes(r.id))
    const userMsg = {
      id: `u_${Date.now()}`,
      role: 'user',
      mode,
      content: trimmed,
      sources: [],
      metadata:
        activeAttachments.length > 0
          ? {
              attachments: activeAttachments.map((r) => ({
                id: r.id,
                filename: r.filename,
                file_type: r.file_type,
              })),
            }
          : {},
    }
    const assistantId = `a_${Date.now()}`
    const initialAssistantMsg = {
      id: assistantId,
      role: 'assistant',
      mode: mode === 'general' ? 'general' : 'video',
      content: '',
      sources: [],
      metadata: {},
      isStreaming: true,
    }

    setMessages((prev) => [...prev, userMsg, initialAssistantMsg])
    if (typeof overrideQuestion !== 'string') {
      setMessage('')
    }
    setIsAsking(true)

    const payload =
      mode === 'general'
        ? {
            mode: 'general',
            question: trimmed,
            reference_ids: selectedRefIds,
          }
        : {
            mode,
            video_id: selectedVideoId || null,
            question: trimmed,
            reference_ids: selectedRefIds,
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
            metadata: replaceData.metadata || m.metadata || {},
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
            metadata: doneData.metadata || m.metadata || {},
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
            metadata: data.metadata || {},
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
                    {item.role === 'user' && item.metadata?.attachments?.length > 0 && (
                      <div className="bubble-attachments-row">
                        {item.metadata.attachments.map((att, idx) => (
                          <span key={att.id || idx} className="bubble-attachment-pill">
                            <IconTranscript size={12} />
                            <span>{att.filename}</span>
                          </span>
                        ))}
                      </div>
                    )}
                    {item.role === 'assistant' ? (
                      item.isStreaming && !item.content ? (
                        <p>Generating response...</p>
                      ) : (
                        <>
                          <ChatMessageRenderer
                            content={item.content}
                            isStreaming={Boolean(item.isStreaming)}
                            onJumpToTimestamp={
                              item.mode === 'video' ? handleJumpToTimestamp : null
                            }
                          />
                          {!item.isStreaming && item.metadata?.interactive_widget && (
                            <ChatInteractiveWidget
                              widget={item.metadata.interactive_widget}
                              onJumpToTimestamp={handleJumpToTimestamp}
                              onTriggerPrompt={(promptTxt) => sendMessage(promptTxt)}
                              onPostResult={(summaryTxt) => sendMessage(summaryTxt)}
                            />
                          )}
                        </>
                      )
                    ) : (
                      <p>{item.content}</p>
                    )}
                    {item.role === 'assistant' &&
                      !item.isStreaming &&
                      item.metadata?.topic_pdf?.topic && (
                        <div className="bubble-pdf-card">
                          <button
                            type="button"
                            className="btn btn-primary bubble-pdf-download-btn"
                            disabled={downloadingPdfKey === item.id}
                            onClick={() =>
                              handleExportTopicPdf({
                                topic: item.metadata.topic_pdf.topic,
                                videoId: item.metadata.topic_pdf.video_id,
                                referenceIds: item.metadata.topic_pdf.reference_ids,
                                sourceText:
                                  item.metadata.topic_pdf.source_text || item.content,
                                key: item.id,
                              })
                            }
                          >
                            <IconTranscript size={14} />
                            <span>
                              {downloadingPdfKey === item.id
                                ? 'Preparing Topic PDF...'
                                : `Download PDF: ${item.metadata.topic_pdf.topic}`}
                            </span>
                          </button>
                        </div>
                      )}
                    {item.role === 'assistant' &&
                      !item.isStreaming &&
                      item.content &&
                      !item.metadata?.topic_pdf?.topic &&
                      !item.metadata?.interactive_widget && (
                        <div className="bubble-action-footer">
                          <button
                            type="button"
                            className="bubble-export-pdf-btn"
                            disabled={downloadingPdfKey === `msg_${item.id}`}
                            onClick={() => {
                              const firstLine = (item.content || '')
                                .split('\n')
                                .find((l) => l.trim())
                                ?.replace(/^[#*\-\s]+/, '')
                                .slice(0, 65)
                              handleExportTopicPdf({
                                topic: firstLine || selectedVideo?.title || 'Study Topic Notes',
                                videoId: item.video_id ?? selectedVideoId,
                                referenceIds: selectedRefIds,
                                sourceText: item.content,
                                key: `msg_${item.id}`,
                              })
                            }}
                          >
                            <IconTranscript size={12} />
                            <span>
                              {downloadingPdfKey === `msg_${item.id}`
                                ? 'Exporting PDF...'
                                : 'Extract Topic to PDF'}
                            </span>
                          </button>
                        </div>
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

          {references.length > 0 && (
            <div className="chat-references-tray" aria-label="Attached references">
              <span className="refs-tray-label">References:</span>
              <div className="refs-chips-list">
                {references.map((ref) => {
                  const active = selectedRefIds.includes(ref.id)
                  return (
                    <div
                      key={ref.id}
                      role="button"
                      tabIndex={0}
                      className={`ref-chip ${active ? 'active' : ''}`}
                      onClick={() => handleToggleRef(ref.id)}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter' || e.key === ' ') handleToggleRef(ref.id)
                      }}
                      title={
                        active
                          ? 'Active in chat context (click to exclude)'
                          : 'Click to include in chat context'
                      }
                    >
                      <IconTranscript size={12} />
                      <span className="ref-chip-name">{ref.filename}</span>
                      <span className="ref-chip-type">{ref.file_type.toUpperCase()}</span>
                      <button
                        type="button"
                        className="ref-chip-remove"
                        onClick={(e) => handleDeleteRef(ref.id, e)}
                        title="Delete reference"
                        aria-label={`Remove ${ref.filename}`}
                      >
                        ×
                      </button>
                    </div>
                  )
                })}
              </div>
            </div>
          )}

          {showTopicPdfBar && (
            <div className="topic-pdf-bar">
              <input
                type="text"
                className="topic-pdf-input"
                placeholder="Enter exact topic to extract in PDF (e.g. HTML tags, SQL Joins, Normalization)..."
                value={topicPdfQuery}
                onChange={(e) => setTopicPdfQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === 'Enter') {
                    e.preventDefault()
                    handleExportTopicPdf({ topic: topicPdfQuery, key: 'bar' })
                  }
                }}
              />
              <button
                type="button"
                className="btn btn-primary"
                disabled={!topicPdfQuery.trim() || downloadingPdfKey === 'bar'}
                onClick={() =>
                  handleExportTopicPdf({ topic: topicPdfQuery, key: 'bar' })
                }
              >
                <IconTranscript size={14} />
                <span>
                  {downloadingPdfKey === 'bar' ? 'Generating...' : 'Download Topic PDF'}
                </span>
              </button>
              <button
                type="button"
                className="btn btn-secondary"
                onClick={() => setShowTopicPdfBar(false)}
              >
                Cancel
              </button>
            </div>
          )}

          <div className="chat-quickplay-bar" aria-label="Interactive study games and tools">
            <span className="quickplay-label">Play &amp; Practice:</span>
            <button
              type="button"
              className="quickplay-pill"
              disabled={!canAsk || isAsking}
              onClick={() => sendMessage('Ask me interactive MCQ questions related to this video')}
            >
              MCQ Quiz
            </button>
            <button
              type="button"
              className="quickplay-pill"
              disabled={!canAsk || isAsking}
              onClick={() => sendMessage('Create interactive flashcards for revision')}
            >
              Flashcards
            </button>
            <button
              type="button"
              className="quickplay-pill"
              disabled={!canAsk || isAsking}
              onClick={() => sendMessage('Play Match Game from this topic')}
            >
              Match Game
            </button>
            <button
              type="button"
              className="quickplay-pill"
              disabled={!canAsk || isAsking}
              onClick={() => sendMessage('Play True or False game from this topic')}
            >
              True / False Game
            </button>
            {selectedVideoId && (
              <button
                type="button"
                className="quickplay-pill"
                disabled={!canAsk || isAsking}
                onClick={() => sendMessage('Extract visual slides from this video')}
              >
                Extract Slides
              </button>
            )}
          </div>

          <form className="chat-input-bar" onSubmit={handleSubmit}>
            <input
              ref={refInputRef}
              type="file"
              multiple
              accept=".pdf,.docx,.pptx,.txt,.md,.csv,.json,.py,.js,.jsx,.ts,.tsx,.html,.css,.sql,.java,.png,.jpg,.jpeg,.webp"
              onChange={handleAttachFiles}
              hidden
            />
            <div className="chat-composer-tools">
              <button
                type="button"
                className="chat-tool-btn"
                onClick={() => refInputRef.current?.click()}
                disabled={isUploadingRef || isAsking}
                title="Attach PDF, DOCX, PPTX, TXT, code, or slide image references"
              >
                <span>{isUploadingRef ? 'Uploading...' : '+ Attach Ref'}</span>
              </button>
              <button
                type="button"
                className={`chat-tool-btn ${showTopicPdfBar ? 'active' : ''}`}
                onClick={() => setShowTopicPdfBar((v) => !v)}
                disabled={isAsking}
                title="Extract a formatted PDF for a specific topic"
              >
                <IconTranscript size={14} />
                <span>Topic PDF</span>
              </button>
            </div>
            <textarea
              rows={2}
              placeholder={
                mode === 'video' && !isVideoReady
                  ? 'Select a Completed video, attach a reference, or switch to Smart Assistant...'
                  : 'Ask questions, attach PDFs/slides, or type "extract pdf for <topic>"...'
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
