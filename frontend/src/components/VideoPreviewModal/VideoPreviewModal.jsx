import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { getVideoStreamUrl } from '../../services/api'
import { IconChat, IconClose, IconTranscript } from '../Icons/Icons'
import './VideoPreviewModal.css'

export default function VideoPreviewModal({ video, onClose }) {
  const [playbackError, setPlaybackError] = useState('')
  const [isBuffering, setIsBuffering] = useState(true)
  const [retryTick, setRetryTick] = useState(0)

  useEffect(() => {
    setPlaybackError('')
    setIsBuffering(true)
    const handleKey = (e) => {
      if (e.key === 'Escape') onClose?.()
    }
    window.addEventListener('keydown', handleKey)
    return () => window.removeEventListener('keydown', handleKey)
  }, [video, onClose])

  if (!video) return null

  const status = video.processing_status || video.status || 'Uploaded'
  const isCompleted = status === 'Completed'
  const streamSrc = getVideoStreamUrl(video)
  const hasTranscript = [
    'Transcription Completed',
    'Preprocessing',
    'Chunking completed',
    'Generating embeddings',
    'Embeddings generated',
    'Indexing',
    'Completed',
  ].includes(status)

  return (
    <div
      className="video-modal-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label={`Preview ${video.title}`}
      onClick={onClose}
    >
      <div className="video-modal-card" onClick={(e) => e.stopPropagation()}>
        <div className="video-modal-header">
          <div>
            <h2>{video.title}</h2>
            <span className="video-modal-status">{status}</span>
          </div>
          <button
            type="button"
            className="video-modal-close"
            onClick={onClose}
            aria-label="Close video preview"
          >
            <IconClose size={20} />
          </button>
        </div>

        <div className="video-modal-player-wrap">
          {playbackError ? (
            <div className="video-modal-error">
              <p>{playbackError}</p>
              <button
                type="button"
                className="btn btn-outline"
                onClick={() => {
                  setPlaybackError('')
                  setIsBuffering(true)
                  setRetryTick((t) => t + 1)
                }}
              >
                Retry Live Stream
              </button>
            </div>
          ) : (
            <>
              {isBuffering && (
                <div className="video-modal-loading">Loading video stream...</div>
              )}
              <video
                key={`${video.id}-${retryTick}`}
                src={streamSrc}
                controls
                autoPlay
                playsInline
                preload="auto"
                className="video-modal-player"
                onLoadedData={() => setIsBuffering(false)}
                onCanPlay={() => setIsBuffering(false)}
                onError={() => {
                  setIsBuffering(false)
                  setPlaybackError(
                    'Unable to load inline live stream right now. Ensure the backend server is running and click Retry Live Stream.',
                  )
                }}
              />
            </>
          )}
        </div>

        {video.description && (
          <p className="video-modal-description">{video.description}</p>
        )}

        <div className="video-modal-footer">
          {isCompleted && (
            <Link
              to={`/chat?videoId=${video.id}`}
              className="btn btn-primary"
              onClick={onClose}
            >
              <IconChat size={16} />
              <span>Open AI Chat</span>
            </Link>
          )}
          {hasTranscript && (
            <Link
              to={`/transcript?videoId=${video.id}`}
              className="btn btn-outline"
              onClick={onClose}
            >
              <IconTranscript size={16} />
              <span>View Transcript &amp; PDF Notes</span>
            </Link>
          )}
          <button type="button" className="btn btn-outline" onClick={onClose}>
            Close
          </button>
        </div>
      </div>
    </div>
  )
}
