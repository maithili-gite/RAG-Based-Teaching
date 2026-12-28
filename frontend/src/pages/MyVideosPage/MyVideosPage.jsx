import { useCallback, useEffect, useState } from 'react'
import {
  deleteVideo,
  getVideos,
  retryVideoProcessing,
} from '../../services/api'
import VideoCard from '../../components/VideoCard/VideoCard'
import VideoPreviewModal from '../../components/VideoPreviewModal/VideoPreviewModal'
import EmptyState from '../../components/EmptyState/EmptyState'
import { IconVideo } from '../../components/Icons/Icons'
import './MyVideosPage.css'

const ACTIVE_STATUSES = new Set([
  'Uploaded',
  'Extracting audio',
  'Audio extracted',
  'Transcribing',
  'Transcription Completed',
  'Preprocessing',
  'Chunking completed',
  'Generating embeddings',
  'Embeddings generated',
  'Indexing',
])

export default function MyVideosPage() {
  const [videos, setVideos] = useState([])
  const [isLoading, setIsLoading] = useState(true)
  const [error, setError] = useState('')
  const [retryingId, setRetryingId] = useState(null)
  const [deletingId, setDeletingId] = useState(null)
  const [previewVideo, setPreviewVideo] = useState(null)
  const [actionError, setActionError] = useState('')

  const fetchVideos = useCallback(async () => {
    try {
      const data = await getVideos()
      setVideos(data.videos || [])
      setError('')
    } catch {
      setError('Unable to load videos. Ensure the FastAPI backend is reachable.')
    } finally {
      setIsLoading(false)
    }
  }, [])

  useEffect(() => {
    fetchVideos()
  }, [fetchVideos])

  useEffect(() => {
    const hasActiveJob = videos.some((v) =>
      ACTIVE_STATUSES.has(v.processing_status),
    )
    if (!hasActiveJob) return

    const interval = setInterval(() => {
      fetchVideos()
    }, 3000)

    return () => clearInterval(interval)
  }, [videos, fetchVideos])

  const handleRetryVideo = async (videoId) => {
    setRetryingId(videoId)
    setActionError('')
    try {
      const result = await retryVideoProcessing(videoId)
      if (result.video) {
        setVideos((prev) =>
          prev.map((v) => (v.id === videoId ? result.video : v)),
        )
      }
    } catch (err) {
      const detail = err.response?.data?.detail || 'Failed to retry processing.'
      setActionError(detail)
      await fetchVideos()
    } finally {
      setRetryingId(null)
    }
  }

  const handleDeleteVideo = async (videoId) => {
    setDeletingId(videoId)
    setActionError('')
    try {
      await deleteVideo(videoId)
      setVideos((prev) => prev.filter((v) => v.id !== videoId))
    } catch (err) {
      const detail = err.response?.data?.detail || 'Failed to delete video.'
      setActionError(detail)
    } finally {
      setDeletingId(null)
    }
  }

  return (
    <div className="my-videos-page">
      <div className="page-header">
        <h1 className="page-title">My Videos</h1>
        <p className="page-subtitle">
          Preview uploaded lectures anytime, monitor real-time processing stages, view transcripts, or open AI Chat once Completed.
        </p>
      </div>

      {actionError && (
        <div className="videos-action-error" role="alert">
          {actionError}
        </div>
      )}

      {isLoading ? (
        <div className="card">
          <EmptyState
            icon={IconVideo}
            title="Loading videos..."
            description="Fetching your uploaded lecture recordings from the server."
          />
        </div>
      ) : error ? (
        <div className="card">
          <EmptyState
            icon={IconVideo}
            title="Backend unavailable"
            description={error}
          />
        </div>
      ) : videos.length === 0 ? (
        <div className="card">
          <EmptyState
            icon={IconVideo}
            title="No videos available"
            description="Use Upload Lecture in the sidebar to upload and preview your first lecture recording."
            actionLabel="Upload Lecture"
            actionTo="/upload"
          />
        </div>
      ) : (
        <div className="videos-grid">
          {videos.map((video) => (
            <VideoCard
              key={video.id}
              video={video}
              onPreview={setPreviewVideo}
              onRetry={handleRetryVideo}
              onDelete={handleDeleteVideo}
              isRetrying={retryingId === video.id}
              isDeleting={deletingId === video.id}
            />
          ))}
        </div>
      )}

      <VideoPreviewModal
        video={previewVideo}
        onClose={() => setPreviewVideo(null)}
      />
    </div>
  )
}
