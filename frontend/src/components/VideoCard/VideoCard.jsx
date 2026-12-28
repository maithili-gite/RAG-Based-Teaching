import { Link } from 'react-router-dom'
import {
  IconVideo,
  IconChat,
  IconTranscript,
  IconClock,
  IconTrash,
} from '../Icons/Icons'
import './VideoCard.css'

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

export default function VideoCard({
  video,
  onRetry,
  onDelete,
  isRetrying = false,
  isDeleting = false,
}) {
  const status = video.processing_status || video.status || 'Uploaded'
  const statusClass = getStatusClass(status)
  const isCompleted = status === 'Completed'
  const canRetry = onRetry && statusClass === 'failed'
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

  const handleDeleteClick = () => {
    if (!onDelete || isDeleting) return
    const confirmed = window.confirm(
      `Are you sure you want to delete "${video.title}"? This will permanently remove the video, transcript, and ChromaDB embeddings.`
    )
    if (confirmed) {
      onDelete(video.id)
    }
  }

  return (
    <article className="card video-card">
      <div className="video-card-top">
        <span className="video-card-thumb">
          <IconVideo size={22} />
        </span>
        <span className={`video-status-badge status-${statusClass}`}>
          {isRetrying ? 'Retrying...' : status}
        </span>
      </div>

      <h3 className="video-card-title">{video.title}</h3>

      <div className="video-card-meta">
        <IconClock size={15} />
        <span>
          Uploaded: {formattedDate}
          {video.duration != null ? ` • ${video.duration}s` : ''}
        </span>
      </div>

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
          <Link to={`/chat?videoId=${video.id}`} className="btn btn-primary">
            <IconChat size={16} />
            <span>Ask Questions</span>
          </Link>
        ) : (
          <button
            type="button"
            className="btn btn-primary"
            disabled
            title="Video Q&A is disabled until processing and ChromaDB indexing are Completed"
          >
            <IconChat size={16} />
            <span>Ask Questions</span>
          </button>
        )}

        {hasTranscript ? (
          <Link to={`/transcript?videoId=${video.id}`} className="btn btn-outline">
            <IconTranscript size={16} />
            <span>View Transcript</span>
          </Link>
        ) : (
          <button
            type="button"
            className="btn btn-outline"
            disabled
            title="Transcript is not ready yet"
          >
            <IconTranscript size={16} />
            <span>View Transcript</span>
          </button>
        )}

        {onDelete && (
          <button
            type="button"
            className="btn btn-danger-outline video-delete-btn"
            onClick={handleDeleteClick}
            disabled={isDeleting || isRetrying}
          >
            <IconTrash size={15} />
            <span>{isDeleting ? 'Deleting...' : 'Delete Video'}</span>
          </button>
        )}
      </div>
    </article>
  )
}
