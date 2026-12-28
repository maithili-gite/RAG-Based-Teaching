import { useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { uploadVideo } from '../../services/api'
import { IconClock, IconSparkles, IconUpload, IconVideo } from '../../components/Icons/Icons'
import './UploadPage.css'

const SUPPORTED_FORMATS = ['MP4', 'AVI', 'MOV', 'MKV']
const ALLOWED_EXTENSIONS = ['.mp4', '.avi', '.mov', '.mkv']

function formatDuration(seconds) {
  if (seconds == null || Number.isNaN(seconds)) return null
  const total = Math.max(0, Math.floor(seconds))
  const hrs = Math.floor(total / 3600)
  const mins = Math.floor((total % 3600) / 60)
  const secs = total % 60
  const pad = (n) => String(n).padStart(2, '0')
  return hrs > 0 ? `${pad(hrs)}:${pad(mins)}:${pad(secs)}` : `${pad(mins)}:${pad(secs)}`
}

export default function UploadPage() {
  const fileInputRef = useRef(null)
  const navigate = useNavigate()
  const [selectedFile, setSelectedFile] = useState(null)
  const [previewUrl, setPreviewUrl] = useState('')
  const [videoDuration, setVideoDuration] = useState(null)
  const [isDragging, setIsDragging] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [autoProcess, setAutoProcess] = useState(true)
  const [isUploading, setIsUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(0)
  const [errorMessage, setErrorMessage] = useState('')

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl)
    }
  }, [previewUrl])

  const handleFileSelect = (file) => {
    if (!file) return
    const dotIndex = file.name.lastIndexOf('.')
    const ext = dotIndex !== -1 ? file.name.slice(dotIndex).toLowerCase() : ''

    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setErrorMessage(
        `Unsupported file format "${ext || 'unknown'}". Allowed formats: MP4, AVI, MOV, MKV.`,
      )
      setSelectedFile(null)
      setPreviewUrl('')
      setVideoDuration(null)
      return
    }

    if (previewUrl) URL.revokeObjectURL(previewUrl)
    const nextUrl = URL.createObjectURL(file)
    setSelectedFile(file)
    setPreviewUrl(nextUrl)
    setVideoDuration(null)

    if (!title.trim()) {
      const nameWithoutExt = file.name.replace(/\.[^/.]+$/, '')
      setTitle(nameWithoutExt)
    }
    setErrorMessage('')
    setUploadProgress(0)
  }

  const handleDragOver = (e) => {
    e.preventDefault()
    setIsDragging(true)
  }

  const handleDragLeave = (e) => {
    e.preventDefault()
    setIsDragging(false)
  }

  const handleDrop = (e) => {
    e.preventDefault()
    setIsDragging(false)
    const droppedFile = e.dataTransfer.files?.[0]
    handleFileSelect(droppedFile)
  }

  const handleBrowseClick = () => {
    fileInputRef.current?.click()
  }

  const handleSubmit = async (e) => {
    e.preventDefault()
    if (!selectedFile) {
      setErrorMessage('Please select a video file before uploading.')
      return
    }
    if (!title.trim()) {
      setErrorMessage('Please enter a video title.')
      return
    }

    const formData = new FormData()
    formData.append('file', selectedFile)
    formData.append('title', title.trim())
    if (description.trim()) {
      formData.append('description', description.trim())
    }

    setIsUploading(true)
    setUploadProgress(0)
    setErrorMessage('')

    try {
      await uploadVideo(
        formData,
        (progressEvent) => {
          if (progressEvent.total) {
            const percent = Math.round(
              (progressEvent.loaded * 100) / progressEvent.total,
            )
            setUploadProgress(percent)
          }
        },
        autoProcess,
      )
      navigate('/videos')
    } catch (err) {
      const detail =
        err.response?.data?.detail ||
        'Failed to upload video. Make sure the FastAPI backend is reachable.'
      setErrorMessage(detail)
    } finally {
      setIsUploading(false)
    }
  }

  const durationText = formatDuration(videoDuration)

  return (
    <div className="upload-page">
      <div className="page-header">
        <h1 className="page-title">Ingest New Lecture</h1>
        <p className="page-subtitle">
          Upload and preview your lecture recording, then index transcripts and embeddings in the cloud.
        </p>
      </div>

      <div className="upload-layout">
        <form className="card upload-form" onSubmit={handleSubmit}>
          <div
            className={`dropzone ${isDragging ? 'dropzone-active' : ''}`}
            onDragOver={handleDragOver}
            onDragLeave={handleDragLeave}
            onDrop={handleDrop}
          >
            <input
              ref={fileInputRef}
              type="file"
              accept=".mp4,.avi,.mov,.mkv"
              className="file-input-hidden"
              onChange={(e) => handleFileSelect(e.target.files?.[0])}
              disabled={isUploading}
            />

            <div className="dropzone-icon">
              <IconUpload size={26} />
            </div>

            {selectedFile ? (
              <div className="selected-file-info">
                <IconVideo size={18} />
                <span className="selected-file-name">{selectedFile.name}</span>
                <span className="selected-file-size">
                  ({(selectedFile.size / (1024 * 1024)).toFixed(2)} MB
                  {durationText ? ` • ${durationText}` : ''})
                </span>
              </div>
            ) : (
              <>
                <p className="dropzone-title">Drag and drop your lecture video here</p>
                <p className="dropzone-subtitle">
                  Supports .mp4, .mov, .avi, or .mkv files up to 2 GB (1-2+ hour lectures)
                </p>
              </>
            )}

            <button
              type="button"
              className="btn btn-outline"
              onClick={handleBrowseClick}
              disabled={isUploading}
            >
              {selectedFile ? 'Change Video File' : 'Browse Files'}
            </button>
          </div>

          {previewUrl && (
            <div className="upload-preview-card">
              <div className="upload-preview-header">
                <span className="upload-preview-title">
                  <IconVideo size={15} />
                  <span>Video Preview</span>
                </span>
                {durationText && (
                  <span className="upload-preview-duration">
                    <IconClock size={13} />
                    <span>{durationText}</span>
                  </span>
                )}
              </div>
              <video
                src={previewUrl}
                controls
                playsInline
                preload="metadata"
                className="upload-preview-player"
                onLoadedMetadata={(e) => {
                  const dur = e.currentTarget.duration
                  if (Number.isFinite(dur)) setVideoDuration(dur)
                }}
              />
            </div>
          )}

          <div className="form-group">
            <label htmlFor="video-title">Lecture Title</label>
            <input
              id="video-title"
              type="text"
              placeholder="e.g., Lecture 04: Linear Regression & Gradient Descent"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              disabled={isUploading}
            />
          </div>

          <div className="form-group">
            <label htmlFor="video-description">Description</label>
            <textarea
              id="video-description"
              rows={3}
              placeholder="Provide a brief overview of topics covered in this lecture..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              disabled={isUploading}
            />
          </div>

          <label className="upload-toggle-card">
            <div className="upload-toggle-info">
              <IconSparkles size={18} />
              <div>
                <strong>Auto-process immediately after upload</strong>
                <span>
                  Extracts 16 kHz MP3, transcribes with Groq Whisper, chunks &amp; indexes in Supabase pgvector
                </span>
              </div>
            </div>
            <input
              type="checkbox"
              checked={autoProcess}
              onChange={(e) => setAutoProcess(e.target.checked)}
              disabled={isUploading}
            />
          </label>

          {isUploading && (
            <div className="upload-progress-wrapper" aria-live="polite">
              <div className="upload-progress-header">
                <span>Uploading lecture to cloud storage...</span>
                <span>{uploadProgress}%</span>
              </div>
              <div className="upload-progress-track">
                <div
                  className="upload-progress-fill"
                  style={{ width: `${uploadProgress}%` }}
                />
              </div>
            </div>
          )}

          {errorMessage && (
            <div className="upload-notice upload-error" role="alert">
              {errorMessage}
            </div>
          )}

          <div className="form-actions">
            <button
              type="submit"
              className="btn btn-dark upload-submit-btn"
              disabled={isUploading}
            >
              <IconSparkles size={17} />
              <span>
                {isUploading
                  ? `Uploading (${uploadProgress}%)...`
                  : autoProcess
                    ? 'Start Processing'
                    : 'Upload Video'}
              </span>
            </button>
          </div>
        </form>

        <aside className="card upload-info-card">
          <h2>Supported Formats</h2>
          <p>
            Ensure your lecture recording is in one of the supported containers below:
          </p>
          <div className="format-tags">
            {SUPPORTED_FORMATS.map((fmt) => (
              <span key={fmt} className="format-tag">
                {fmt}
              </span>
            ))}
          </div>

          <div className="upload-tips">
            <h3>Cloud Pipeline Tips</h3>
            <ul>
              <li>Preview your video locally above before uploading.</li>
              <li>Audio is extracted at 24 kbps MP3 and auto-split into parallel 15-minute Groq Whisper chunks for fast 1-2 hour processing.</li>
              <li>Once transcribed, generate PDF study notes with slide keyframes and concept flowcharts.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  )
}
