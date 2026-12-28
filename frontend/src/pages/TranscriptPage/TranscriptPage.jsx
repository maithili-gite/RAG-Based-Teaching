import { useEffect, useRef, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { getTranscript, getVideoStreamUrl, getVideos } from '../../services/api'
import EmptyState from '../../components/EmptyState/EmptyState'
import StudyNotesPanel from '../../components/StudyNotesPanel/StudyNotesPanel'
import {
  IconSearch,
  IconTranscript,
  IconClock,
  IconVideo,
} from '../../components/Icons/Icons'
import './TranscriptPage.css'

function formatTimestamp(seconds) {
  const totalSeconds = Math.max(0, Math.floor(Number(seconds) || 0))
  const hrs = Math.floor(totalSeconds / 3600)
  const mins = Math.floor((totalSeconds % 3600) / 60)
  const secs = totalSeconds % 60
  const pad = (n) => String(n).padStart(2, '0')
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`
}

function HighlightedText({ text, query }) {
  const cleanQuery = query.trim()
  if (!cleanQuery) return <>{text}</>
  const escaped = cleanQuery.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')
  const parts = String(text || '').split(new RegExp(`(${escaped})`, 'gi'))
  return (
    <>
      {parts.map((part, idx) =>
        part.toLowerCase() === cleanQuery.toLowerCase() ? (
          <mark key={idx} className="transcript-highlight">
            {part}
          </mark>
        ) : (
          part
        ),
      )}
    </>
  )
}

export default function TranscriptPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlVideoId = searchParams.get('videoId') || ''
  const videoRef = useRef(null)

  const [videos, setVideos] = useState([])
  const [selectedVideoId, setSelectedVideoId] = useState(urlVideoId)
  const [transcriptState, setTranscriptState] = useState({
    loading: false,
    status: 'idle',
    message: '',
    language: '',
    segments: [],
  })
  const [searchQuery, setSearchQuery] = useState('')
  const [activeTimestamp, setActiveTimestamp] = useState(null)
  const [showNotes, setShowNotes] = useState(false)

  useEffect(() => {
    let active = true
    const loadVideos = async () => {
      try {
        const data = await getVideos()
        const list = data.videos || []
        if (!active) return
        setVideos(list)
        if (!urlVideoId && list.length > 0) {
          const preferred =
            list.find(
              (v) =>
                v.processing_status === 'Completed' ||
                v.processing_status === 'Embeddings generated' ||
                v.processing_status === 'Chunking completed' ||
                v.processing_status === 'Transcription Completed' ||
                v.processing_status === 'Transcription completed',
            ) || list[0]
          setSelectedVideoId(preferred.id)
        }
      } catch {
        // Handled when transcript fetch runs or empty state shows
      }
    }
    loadVideos()
    return () => {
      active = false
    }
  }, [urlVideoId])

  useEffect(() => {
    if (!selectedVideoId) return
    let active = true
    setActiveTimestamp(null)

    const loadTranscript = async () => {
      setTranscriptState((prev) => ({ ...prev, loading: true }))
      try {
        const data = await getTranscript(selectedVideoId)
        if (!active) return
        setTranscriptState({
          loading: false,
          status: data.status,
          message: data.message || '',
          language: data.language || '',
          segments: data.segments || [],
        })
      } catch (err) {
        if (!active) return
        setTranscriptState({
          loading: false,
          status: 'error',
          message:
            err.response?.data?.detail ||
            'Unable to fetch transcript. Ensure the FastAPI backend is reachable.',
          language: '',
          segments: [],
        })
      }
    }

    loadTranscript()
    return () => {
      active = false
    }
  }, [selectedVideoId])

  const handleVideoChange = (e) => {
    const newId = e.target.value
    setSelectedVideoId(newId)
    if (newId) {
      setSearchParams({ videoId: newId })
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

  const selectedVideo = videos.find((v) => v.id === selectedVideoId)
  const filteredSegments = transcriptState.segments.filter((seg) =>
    (seg.text || '').toLowerCase().includes(searchQuery.toLowerCase()),
  )

  return (
    <div className="transcript-page">
      <div className="transcript-header-row">
        <div className="page-header" style={{ marginBottom: 0 }}>
          <h1 className="page-title">Transcript Explorer</h1>
          <p className="page-subtitle">
            Search lecture text, click any timestamp to jump directly in the video preview, or generate PDF study notes.
          </p>
        </div>

        {selectedVideoId && transcriptState.status === 'success' && (
          <button
            type="button"
            className="btn btn-dark"
            onClick={() => setShowNotes((prev) => !prev)}
          >
            <IconTranscript size={16} />
            <span>{showNotes ? 'Hide PDF Notes' : 'Generate PDF Notes'}</span>
          </button>
        )}
      </div>

      <div className="card transcript-toolbar">
        {videos.length > 0 && (
          <div className="transcript-video-select">
            <label htmlFor="transcript-video-picker">Lecture Video:</label>
            <select
              id="transcript-video-picker"
              value={selectedVideoId}
              onChange={handleVideoChange}
            >
              {videos.map((v) => (
                <option key={v.id} value={v.id}>
                  {v.title} ({v.processing_status})
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="transcript-search-box">
          <IconSearch size={18} className="search-icon" />
          <input
            type="text"
            placeholder="Search transcript keywords..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            aria-label="Search transcript"
          />
          {searchQuery.trim() && (
            <span className="transcript-match-pill">
              {filteredSegments.length}{' '}
              {filteredSegments.length === 1 ? 'match' : 'matches'}
            </span>
          )}
        </div>
      </div>

      {selectedVideoId && showNotes && transcriptState.status === 'success' && (
        <div className="card transcript-notes-card">
          <StudyNotesPanel
            videoId={selectedVideoId}
            videoTitle={selectedVideo?.title}
            canGenerate
            onJumpToTimestamp={handleJumpToTimestamp}
          />
        </div>
      )}

      <div className="transcript-workspace-grid">
        {selectedVideoId && (
          <div className="card transcript-player-card">
            <div className="transcript-player-header">
              <span className="transcript-player-title">
                <IconVideo size={16} />
                <span>Lecture Video Preview</span>
              </span>
              <span className="transcript-player-hint">
                {activeTimestamp != null
                  ? `Playing from ${formatTimestamp(activeTimestamp)}`
                  : 'Click any timestamp to jump'}
              </span>
            </div>
            <video
              ref={videoRef}
              key={selectedVideoId}
              src={getVideoStreamUrl(selectedVideo || selectedVideoId)}
              controls
              playsInline
              preload="metadata"
              className="transcript-video-player"
            />
          </div>
        )}

        <div className="card transcript-content-card">
          {transcriptState.loading ? (
            <EmptyState
              icon={IconTranscript}
              title="Loading transcript..."
              description="Fetching transcript segments and timestamps."
            />
          ) : !selectedVideoId ? (
            <EmptyState
              icon={IconTranscript}
              title="No transcript available"
              description="Upload and transcribe a lecture video to view its timestamped transcript here."
              actionLabel="Go to My Videos"
              actionTo="/videos"
            />
          ) : transcriptState.status !== 'success' ? (
            <EmptyState
              icon={IconTranscript}
              title={
                transcriptState.status === 'processing'
                  ? 'Transcription in progress'
                  : transcriptState.status === 'failed'
                    ? 'Transcription failed'
                    : 'Transcript not ready'
              }
              description={
                transcriptState.message ||
                'Wait for Groq Whisper transcription to finish on My Videos.'
              }
              actionLabel="Go to My Videos"
              actionTo="/videos"
            />
          ) : filteredSegments.length === 0 ? (
            <EmptyState
              icon={IconTranscript}
              title="No matching segments"
              description="Try a different search keyword or clear the search box."
            />
          ) : (
            <ul className="transcript-list">
              {filteredSegments.map((segment, index) => (
                <li key={segment.id ?? index} className="transcript-row">
                  <button
                    type="button"
                    className="transcript-timestamp transcript-timestamp-btn"
                    onClick={() => handleJumpToTimestamp(segment.start)}
                    title="Click to jump to this moment in the video preview"
                  >
                    <IconClock size={14} />
                    <span>
                      {formatTimestamp(segment.start)} -{' '}
                      {formatTimestamp(segment.end)}
                    </span>
                  </button>
                  <p className="transcript-text">
                    <HighlightedText text={segment.text} query={searchQuery} />
                  </p>
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  )
}
