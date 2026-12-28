import { Link } from 'react-router-dom'
import { getVideoStreamUrl } from '../../services/api'
import {
  IconVideo,
  IconChat,
  IconTranscript,
  IconClock,
  IconTrash,
  IconPlay,
} from '../Icons/Icons'
import './VideoCard.css'

const PIPELINE_STEPS = [
  { key: 'audio', label: 'Audio' },
  { key: 'whisper', label: 'Whisper' },
  { key: 'chunk', label: 'Chunks' },
  { key: 'embed', label: 'Embed' },
  { key: 'done', label: 'Ready' },
]

function getStepIndex(statusClass) {
  if (statusClass === 'final-completed') return 5
  if (statusClass === 'indexing' || statusClass === 'embedded') return 4
  if (statusClass === 'embedding' || statusClass === 'chunked') return 3
  if (statusClass === 'preprocessing' || statusClass === 'completed') return 2
  if (statusClass === 'transcribing' || statusClass === 'extracted') return 1
  if (statusClass === 'extracting') return 0
  return -1
}

function getStatusClass(status) {
  const normalized = (status || 'Uploaded').toLowerCase()
  if (normalized === 'completed') return 'final-completed'
  if (normalized === 'indexing') return 'indexing'
  if (normalized === 'embeddings generated') return 'embedded'
  if (normalized === 'generating embeddings') return 'embedding'
  if (normalized === 'chunking completed') return 'chunked'
  if (normalized === 'preprocessing') return 'preprocessing'
  if (normalized === 'transcription completed') return 'completed'
  if (normalized === 'transcribing') return 'transcribing'
  if (normalized === 'audio extracted' || normalized === 'processed') return 'extracted'
  if (normalized === 'extracting audio' || normalized === 'processing') return 'extracting'
  if (normalized === 'failed') return 'failed'
  return 'uploaded'
}

function formatDuration(seconds) {
  if (seconds == null) return null
  const total = Math.max(0, Math.floor(Number(seconds) || 0))
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  const pad = (n) => String(n).padStart(2, '0')
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`
}

export default function VideoCard({
  video,
  onPreview,
  onRetry,
  onDelete,
  isRetrying = false,
  isDeleting = false,
}) {
  const status = video.processing_status || video.status || 'Uploaded'
  const statusClass = getStatusClass(status)
  const isCompleted = status === 'Completed'
  const canRetry = onRetry && statusClass === 'failed'
  const stepIndex = getStepIndex(statusClass)
  const hasTranscript =
    statusClass === 'completed' ||
    statusClass === 'preprocessing' ||
    statusClass === 'chunked' ||
    statusClass === 'embedding' ||
    statusClass === 'embedded' ||
    statusClass === 'indexing' ||
    statusClass === 'final-completed'

  const rawDate = video.upload_date || video.uploadDate
  const formattedDate = rawDate
    ? new Date(rawDate).toLocaleDateString(undefined, {
        year: 'numeric',
        month: 'short',
        day: 'numeric',
      })
    : '—'
  const durationLabel = formatDuration(video.duration)

  const handleDeleteClick = () => {
    if (!onDelete || isDeleting) return
    const confirmed = window.confirm(
      `Are you sure you want to delete "${video.title}"? This will permanently remove the video, transcript, and vector embeddings.`,
    )
    if (confirmed) {
      onDelete(video.id)
    }
  }

  return (
    <article className="card video-card">
      <div
        className="video-card-preview"
        onClick={() => onPreview?.(video)}
        role={onPreview ? 'button' : undefined}
        tabIndex={onPreview ? 0 : undefined}
        onKeyDown={(e) => {
          if (onPreview && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault()
            onPreview(video)
          }
        }}
        title="Click to preview lecture video"
      >
        <video
          src={getVideoStreamUrl(video)}
          preload="metadata"
          muted
          playsInline
          className="video-card-preview-media"
          onLoadedMetadata={(e) => {
            const vid = e.currentTarget
            if (vid.currentTime === 0 && Number.isFinite(vid.duration) && vid.duration > 0.5) {
              vid.currentTime = 0.5
            }
          }}
        />
        <div className="video-card-preview-overlay">
          <span className="video-preview-play-btn">
            <IconPlay size={16} />
            <span>Preview</span>
          </span>
        </div>
        {durationLabel && (
          <span className="video-duration-pill">{durationLabel}</span>
        )}
      </div>

      <div className="video-card-body">
        <div className="video-card-top">
          <span className="video-card-meta">
            <IconClock size={14} />
            <span>{formattedDate}</span>
          </span>
          <span className={`video-status-badge status-${statusClass}`}>
            {isRetrying ? 'Retrying...' : status}
          </span>
        </div>

        <h3 className="video-card-title">{video.title}</h3>

        {statusClass !== 'failed' && (
          <div className="video-stepper" aria-label="Processing progress">
            {PIPELINE_STEPS.map((step, idx) => (
              <div
                key={step.key}
                className={`stepper-item ${
                  idx < stepIndex ? 'done' : idx === stepIndex ? 'active' : ''
                }`}
              >
                <span className="stepper-dot" />
                <span className="stepper-label">{step.label}</span>
              </div>
            ))}
          </div>
        )}

        {statusClass === 'failed' && video.error_message && (
          <p className="video-card-error">{video.error_message}</p>
        )}

        <div className="video-card-actions">
          {canRetry && (
            <button
              type="button"
              className="btn btn-secondary video-extract-btn"
              onClick={() => onRetry(video.id)}
              disabled={isRetrying || isDeleting}
            >
              {isRetrying ? 'Retrying...' : 'Retry Processing'}
            </button>
          )}

          {isCompleted ? (
            <Link to={`/chat?videoId=${video.id}`} className="btn btn-dark">
              <IconChat size={15} />
              <span>Open Chat</span>
            </Link>
          ) : (
            <button
              type="button"
              className="btn btn-dark"
              disabled
              title="AI Chat unlocks once vector indexing is Completed"
            >
              <IconChat size={15} />
              <span>Open Chat</span>
            </button>
          )}

          {hasTranscript ? (
            <Link to={`/transcript?videoId=${video.id}`} className="btn btn-outline">
              <IconTranscript size={15} />
              <span>Transcript &amp; PDF</span>
            </Link>
          ) : (
            <button
              type="button"
              className="btn btn-outline"
              disabled
              title="Transcript is not ready yet"
            >
              <IconTranscript size={15} />
              <span>Transcript</span>
            </button>
          )}

          {onPreview && (
            <button
              type="button"
              className="btn btn-outline"
              onClick={() => onPreview(video)}
            >
              <IconVideo size={15} />
              <span>Preview Video</span>
            </button>
          )}

          {onDelete && (
            <button
              type="button"
              className="btn btn-danger-outline video-delete-btn"
              onClick={handleDeleteClick}
              disabled={isDeleting || isRetrying}
            >
              <IconTrash size={14} />
              <span>{isDeleting ? 'Deleting...' : 'Delete'}</span>
            </button>
          )}
        </div>
      </div>
    </article>
  )
}
