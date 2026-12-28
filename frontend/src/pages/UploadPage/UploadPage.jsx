import { useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { uploadVideo } from '../../services/api'
import { IconUpload, IconVideo } from '../../components/Icons/Icons'
import './UploadPage.css'

const SUPPORTED_FORMATS = ['MP4', 'AVI', 'MOV', 'MKV']
const ALLOWED_EXTENSIONS = ['.mp4', '.avi', '.mov', '.mkv']

export default function UploadPage() {
  const fileInputRef = useRef(null)
  const navigate = useNavigate()
  const [selectedFile, setSelectedFile] = useState(null)
  const [isDragging, setIsDragging] = useState(false)
  const [title, setTitle] = useState('')
  const [description, setDescription] = useState('')
  const [isUploading, setIsUploading] = useState(false)
  const [uploadProgress, setUploadProgress] = useState(0)
  const [errorMessage, setErrorMessage] = useState('')

  const handleFileSelect = (file) => {
    if (!file) return
    const dotIndex = file.name.lastIndexOf('.')
    const ext = dotIndex !== -1 ? file.name.slice(dotIndex).toLowerCase() : ''

    if (!ALLOWED_EXTENSIONS.includes(ext)) {
      setErrorMessage(
        `Unsupported file format "${ext || 'unknown'}". Allowed formats: MP4, AVI, MOV, MKV.`
      )
      setSelectedFile(null)
      return
    }

    setSelectedFile(file)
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
      await uploadVideo(formData, (progressEvent) => {
        if (progressEvent.total) {
          const percent = Math.round(
            (progressEvent.loaded * 100) / progressEvent.total
          )
          setUploadProgress(percent)
        }
      })
      navigate('/videos')
    } catch (err) {
      const detail =
        err.response?.data?.detail ||
        'Failed to upload video. Make sure the FastAPI backend is running on port 8000.'
      setErrorMessage(detail)
    } finally {
      setIsUploading(false)
    }
  }

  return (
    <div className="upload-page">
      <div className="page-header">
        <h1 className="page-title">Upload Video</h1>
        <p className="page-subtitle">
          Add a new lecture recording to your RAG-Based AI Teaching Assistant workspace.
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
              <IconUpload size={28} />
            </div>

            {selectedFile ? (
              <div className="selected-file-info">
                <IconVideo size={18} />
                <span className="selected-file-name">{selectedFile.name}</span>
                <span className="selected-file-size">
                  ({(selectedFile.size / (1024 * 1024)).toFixed(2)} MB)
                </span>
              </div>
            ) : (
              <>
                <p className="dropzone-title">Drag and drop your video file here</p>
                <p className="dropzone-subtitle">or browse from your computer</p>
              </>
            )}

            <button
              type="button"
              className="btn btn-outline"
              onClick={handleBrowseClick}
              disabled={isUploading}
            >
              Browse Files
            </button>
          </div>

          <div className="form-group">
            <label htmlFor="video-title">Video Title</label>
            <input
              id="video-title"
              type="text"
              placeholder="e.g., Lecture 01 - Introduction to Neural Networks"
              value={title}
              onChange={(e) => setTitle(e.target.value)}
              disabled={isUploading}
            />
          </div>

          <div className="form-group">
            <label htmlFor="video-description">Description</label>
            <textarea
              id="video-description"
              rows={4}
              placeholder="Provide a brief overview of topics covered in this lecture..."
              value={description}
              onChange={(e) => setDescription(e.target.value)}
              disabled={isUploading}
            />
          </div>

          {isUploading && (
            <div className="upload-progress-wrapper" aria-live="polite">
              <div className="upload-progress-header">
                <span>Uploading video...</span>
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
              className="btn btn-primary"
              disabled={isUploading}
            >
              <IconUpload size={18} />
              <span>{isUploading ? `Uploading (${uploadProgress}%)` : 'Upload Video'}</span>
            </button>
          </div>
        </form>

        <aside className="card upload-info-card">
          <h2>Supported Formats</h2>
          <p>
            Ensure your lecture recording is in one of the supported video
            containers below:
          </p>
          <div className="format-tags">
            {SUPPORTED_FORMATS.map((fmt) => (
              <span key={fmt} className="format-tag">
                {fmt}
              </span>
            ))}
          </div>

          <div className="upload-tips">
            <h3>Preparation Tips</h3>
            <ul>
              <li>Clear audio improves transcription and retrieval accuracy.</li>
              <li>Use descriptive titles so lectures are easy to identify.</li>
              <li>Maximum file size per upload is 500 MB.</li>
            </ul>
          </div>
        </aside>
      </div>
    </div>
  )
}
