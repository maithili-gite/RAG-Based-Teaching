import { useEffect, useState } from 'react'
import { useSearchParams } from 'react-router-dom'
import { getTranscript, getVideos } from '../../services/api'
import EmptyState from '../../components/EmptyState/EmptyState'
import StudyNotesPanel from '../../components/StudyNotesPanel/StudyNotesPanel'
import { IconSearch, IconTranscript, IconClock } from '../../components/Icons/Icons'
import './TranscriptPage.css'

function formatTimestamp(seconds) {
  const totalSeconds = Math.max(0, Math.floor(Number(seconds) || 0))
  const hrs = Math.floor(totalSeconds / 3600)
  const mins = Math.floor((totalSeconds % 3600) / 60)
  const secs = totalSeconds % 60
  const pad = (n) => String(n).padStart(2, '0')
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`
}

export default function TranscriptPage() {
  const [searchParams, setSearchParams] = useSearchParams()
  const urlVideoId = searchParams.get('videoId') || ''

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
                v.processing_status === 'Transcription completed'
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
            'Unable to fetch transcript. Ensure the FastAPI backend is running.',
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

  const filteredSegments = transcriptState.segments.filter((seg) =>
    (seg.text || '').toLowerCase().includes(searchQuery.toLowerCase())
  )

  return (
    <div className="transcript-page">
      <div className="page-header">
        <h1 className="page-title">Transcript</h1>
        <p className="page-subtitle">
          Browse timestamped lecture text and search for specific topics.
        </p>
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
        </div>
      </div>

      {selectedVideoId && transcriptState.status === 'success' && (
        <div className="card transcript-notes-card">
          <StudyNotesPanel
            videoId={selectedVideoId}
            videoTitle={videos.find((v) => v.id === selectedVideoId)?.title}
            canGenerate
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
              'Extract audio and run Whisper transcription from My Videos.'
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
                <span className="transcript-timestamp">
                  <IconClock size={14} />
                  <span>
                    {formatTimestamp(segment.start)} - {formatTimestamp(segment.end)}
                  </span>
                </span>
                <p className="transcript-text">{segment.text}</p>
              </li>
            ))}
          </ul>
        )}
      </div>
    </div>
  )
}
