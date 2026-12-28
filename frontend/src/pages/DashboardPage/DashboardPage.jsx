import { useEffect, useState } from 'react'
import { Link } from 'react-router-dom'
import { deleteVideo, getVideos } from '../../services/api'
import StatCard from '../../components/StatCard/StatCard'
import EmptyState from '../../components/EmptyState/EmptyState'
import VideoCard from '../../components/VideoCard/VideoCard'
import {
  IconVideo,
  IconCheckCircle,
  IconClock,
} from '../../components/Icons/Icons'
import './DashboardPage.css'

export default function DashboardPage() {
  const [videos, setVideos] = useState([])
  const [deletingId, setDeletingId] = useState(null)
  const [actionError, setActionError] = useState('')

  useEffect(() => {
    let active = true
    const loadDashboard = async () => {
      try {
        const videoData = await getVideos()
        if (active) {
          setVideos(videoData.videos || [])
        }
      } catch {
        // Leave empty state if backend is offline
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

  const stats = {
    totalVideos: videos.length,
    processedVideos: videos.filter(
      (v) => v.processing_status === 'Completed'
    ).length,
    processingVideos: videos.filter(
      (v) =>
        v.processing_status === 'Uploaded' ||
        v.processing_status === 'Extracting audio' ||
        v.processing_status === 'Audio extracted' ||
        v.processing_status === 'Transcribing' ||
        v.processing_status === 'Transcription Completed' ||
        v.processing_status === 'Preprocessing' ||
        v.processing_status === 'Chunking completed' ||
        v.processing_status === 'Generating embeddings' ||
        v.processing_status === 'Embeddings generated' ||
        v.processing_status === 'Indexing'
    ).length,
  }
  const recentVideos = videos.slice(0, 3)

  return (
    <div className="dashboard-page">
      <div className="page-header">
        <h1 className="page-title">Dashboard</h1>
        <p className="page-subtitle">
          Overview of your uploaded lectures and processing status.
        </p>
      </div>

      <section className="stats-grid" aria-label="Key metrics">
        <StatCard
          title="Total Uploaded Videos"
          value={stats.totalVideos}
          icon={IconVideo}
          accent="cyan"
        />
        <StatCard
          title="Processed Videos"
          value={stats.processedVideos}
          icon={IconCheckCircle}
          accent="navy"
        />
        <StatCard
          title="Processing Videos"
          value={stats.processingVideos}
          icon={IconClock}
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
            <h2>Recent Videos</h2>
            <p>Your latest uploaded course recordings</p>
          </div>
          <Link to="/videos" className="btn btn-outline">
            View All Videos
          </Link>
        </div>

        {recentVideos.length === 0 ? (
          <EmptyState
            icon={IconVideo}
            title="No videos uploaded yet"
            description="Select Upload Video in the sidebar to upload your first lecture recording."
          />
        ) : (
          <div className="recent-videos-grid">
            {recentVideos.map((video) => (
              <VideoCard
                key={video.id}
                video={video}
                onDelete={handleDeleteVideo}
                isDeleting={deletingId === video.id}
              />
            ))}
          </div>
        )}
      </section>
    </div>
  )
}
