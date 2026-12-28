import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { deleteVideo, getChatStats, getVideos } from '../../services/api'
import StatCard from '../../components/StatCard/StatCard'
import EmptyState from '../../components/EmptyState/EmptyState'
import VideoCard from '../../components/VideoCard/VideoCard'
import VideoPreviewModal from '../../components/VideoPreviewModal/VideoPreviewModal'
import {
  IconVideo,
  IconCheckCircle,
  IconChat,
} from '../../components/Icons/Icons'
import './DashboardPage.css'

export default function DashboardPage() {
  const [videos, setVideos] = useState([])
  const [totalQuestions, setTotalQuestions] = useState(0)
  const [deletingId, setDeletingId] = useState(null)
  const [previewVideo, setPreviewVideo] = useState(null)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    let active = true
    const loadDashboard = async () => {
      try {
        const [videoData, chatStats] = await Promise.allSettled([
          getVideos(),
          getChatStats(),
        ])
        if (!active) return
        if (videoData.status === 'fulfilled') {
          setVideos(videoData.value.videos || [])
        }
        if (chatStats.status === 'fulfilled') {
          setTotalQuestions(chatStats.value.total_questions || 0)
        }
      } catch {
        // Keep empty state if backend is offline
      }
    }
    loadDashboard()
    return () => {
      active = false
    }
  }, [])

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

  const totalVideos = videos.length
  const processedVideos = videos.filter(
    (v) => v.processing_status === 'Completed',
  ).length
  const indexedPct =
    totalVideos > 0 ? Math.round((processedVideos / totalVideos) * 100) : 0
  const recentVideos = videos.slice(0, 3)

  return (
    <div className="dashboard-page">
      <div className="dashboard-top-row">
        <div className="page-header" style={{ marginBottom: 0 }}>
          <h1 className="page-title">Welcome back to LectureAI</h1>
          <p className="page-subtitle">
            Review your indexed lectures, preview uploaded videos, ask citation-backed
            questions, and export study notes.
          </p>
        </div>

        <Link to="/chat" className="btn btn-outline">
          <IconChat size={16} />
          <span>Ask AI Assistant</span>
        </Link>
      </div>

      <section className="stats-grid" aria-label="Key metrics">
        <StatCard
          title="Total Uploaded Videos"
          value={totalVideos}
          sublabel={totalVideos > 0 ? 'Stored in Supabase Cloud' : 'Ready for upload'}
          icon={IconVideo}
          accent="cyan"
        />
        <StatCard
          title="Processed Videos"
          value={processedVideos}
          sublabel={`${indexedPct}% RAG indexed`}
          icon={IconCheckCircle}
          accent="navy"
        />
        <StatCard
          title="Total Questions Asked"
          value={totalQuestions}
          sublabel="Grounded & general Q&A"
          icon={IconChat}
          accent="cyan"
        />
      </section>

      {actionError && (
        <div className="videos-action-error" role="alert">
          {actionError}
        </div>
      )}

      <section className="card recent-videos-panel">
        <div className="panel-header">
          <div>
            <h2>Recent Lectures</h2>
            <p>Preview uploaded recordings or jump straight into AI Chat</p>
          </div>
          <Link to="/videos" className="btn btn-outline">
            View all lectures &rarr;
          </Link>
        </div>

        {recentVideos.length === 0 ? (
          <EmptyState
            icon={IconVideo}
            title="No videos uploaded yet"
            description="Select Upload Lecture in the sidebar to upload and preview your first lecture recording."
            actionLabel="Upload Lecture"
            actionTo="/upload"
          />
        ) : (
          <div className="recent-videos-grid">
            {recentVideos.map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onPreview={setPreviewVideo}
                onDelete={handleDeleteVideo}
                isDeleting={deletingId === video.id}
              />
            ))}
          </div>
        )}
      </section>

      <VideoPreviewModal
        video={previewVideo}
        onClose={() => setPreviewVideo(null)}
      />
    </div>
  )
}
