import axios from 'axios'

const API_BASE_URL = import.meta.env.VITE_API_BASE_URL || 'http://127.0.0.1:8000'
const TOKEN_STORAGE_KEY = 'lectureai_token'

export const getAuthToken = () => localStorage.getItem(TOKEN_STORAGE_KEY) || ''

export const setAuthToken = (token) => {
  if (token) {
    localStorage.setItem(TOKEN_STORAGE_KEY, token)
  } else {
    localStorage.removeItem(TOKEN_STORAGE_KEY)
  }
}

export const clearAuthToken = () => {
  localStorage.removeItem(TOKEN_STORAGE_KEY)
}

const apiClient = axios.create({
  baseURL: API_BASE_URL,
  timeout: 60000,
  headers: {
    'Content-Type': 'application/json',
  },
})

apiClient.interceptors.request.use((config) => {
  const token = getAuthToken()
  if (token) {
    config.headers = config.headers || {}
    config.headers.Authorization = `Bearer ${token}`
  }
  return config
})

export const getVideoStreamUrl = (videoOrId) => {
  if (videoOrId && typeof videoOrId === 'object') {
    if (videoOrId.stream_url) return videoOrId.stream_url
    const id = videoOrId.id
    if (!id) return ''
    const token = getAuthToken()
    const base = `${API_BASE_URL}/api/videos/${id}/stream`
    return token ? `${base}?token=${encodeURIComponent(token)}` : base
  }
  const token = getAuthToken()
  const base = `${API_BASE_URL}/api/videos/${videoOrId}/stream`
  return token ? `${base}?token=${encodeURIComponent(token)}` : base
}

export const registerUser = async (payload) => {
  const response = await apiClient.post('/api/auth/register', payload)
  return response.data
}

export const loginUser = async (payload) => {
  const response = await apiClient.post('/api/auth/login', payload)
  return response.data
}

export const getCurrentUser = async () => {
  const response = await apiClient.get('/api/auth/me')
  return response.data
}

export const checkBackendHealth = async () => {
  const startedAt = performance.now()
  const response = await apiClient.get('/api/health')
  const latencyMs = Math.round(performance.now() - startedAt)
  return { ...response.data, latencyMs }
}

export const getChatStats = async () => {
  const response = await apiClient.get('/api/chat/stats')
  return response.data
}

export const getVideos = async () => {
  const response = await apiClient.get('/api/videos')
  return response.data
}

export const getVideoById = async (videoId) => {
  const response = await apiClient.get(`/api/videos/${videoId}`)
  return response.data
}

export const uploadVideo = async (formData, onUploadProgress, autoProcess = true) => {
  const response = await apiClient.post('/api/videos/upload', formData, {
    params: { auto_process: autoProcess },
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    timeout: 0,
    onUploadProgress,
  })
  return response.data
}

export const deleteVideo = async (videoId) => {
  const response = await apiClient.delete(`/api/videos/${videoId}`)
  return response.data
}

export const processVideo = async (videoId, force = false) => {
  const response = await apiClient.post(`/api/videos/${videoId}/process`, null, {
    params: { force },
    timeout: 0,
  })
  return response.data
}

export const transcribeVideo = async (videoId, force = false) => {
  const response = await apiClient.post(`/api/videos/${videoId}/transcribe`, null, {
    params: { force },
  })
  return response.data
}

export const chunkVideo = async (videoId, force = false) => {
  const response = await apiClient.post(`/api/videos/${videoId}/chunk`, null, {
    params: { force },
  })
  return response.data
}

export const getVideoChunks = async (videoId) => {
  const response = await apiClient.get(`/api/videos/${videoId}/chunks`)
  return response.data
}

export const embedVideo = async (videoId, force = false) => {
  const response = await apiClient.post(`/api/videos/${videoId}/embed`, null, {
    params: { force },
    timeout: 0,
  })
  return response.data
}

export const indexVideo = async (videoId) => {
  const response = await apiClient.post(`/api/videos/${videoId}/index`)
  return response.data
}

export const searchVideos = async (payload) => {
  const response = await apiClient.post('/api/videos/search', payload)
  return response.data
}

export const retryVideoProcessing = async (videoId, force = false) => {
  const response = await apiClient.post(`/api/videos/${videoId}/retry`, null, {
    params: { force },
  })
  return response.data
}

export const askQuestion = async (payload) => {
  const response = await apiClient.post('/api/chat/ask', payload, {
    timeout: 180000,
  })
  return response.data
}

export const askQuestionStream = async (
  payload,
  { onMeta, onToken, onReset, onReplace, onDone, signal } = {},
) => {
  const token = getAuthToken()
  const headers = {
    'Content-Type': 'application/json',
  }
  if (token) {
    headers.Authorization = `Bearer ${token}`
  }

  const response = await fetch(`${API_BASE_URL}/api/chat/ask/stream`, {
    method: 'POST',
    headers,
    body: JSON.stringify(payload),
    signal,
  })

  if (!response.ok) {
    let detail = 'Failed to generate an answer.'
    try {
      const errData = await response.json()
      if (errData?.detail) detail = errData.detail
    } catch {
      // Ignore non-JSON error responses
    }
    const err = new Error(detail)
    err.status = response.status
    throw err
  }

  if (!response.body) {
    const fallbackData = await askQuestion(payload)
    onDone?.(fallbackData)
    return fallbackData
  }

  const reader = response.body.getReader()
  const decoder = new TextDecoder()
  let buffer = ''
  let finalResult = null

  const processBlock = (block) => {
    const lines = block.split(/\r?\n/)
    for (const rawLine of lines) {
      const line = rawLine.trim()
      if (!line.startsWith('data:')) continue
      const jsonStr = line.slice(5).trim()
      if (!jsonStr) continue

      const eventData = JSON.parse(jsonStr)
      const type = eventData.event

      if (type === 'meta') {
        onMeta?.(eventData)
      } else if (type === 'token') {
        onToken?.(eventData.text || '')
      } else if (type === 'reset') {
        onReset?.(eventData)
      } else if (type === 'replace') {
        onReplace?.(eventData)
      } else if (type === 'done') {
        finalResult = eventData
        onDone?.(eventData)
      } else if (type === 'error') {
        throw new Error(eventData.detail || 'Streaming generation failed.')
      }
    }
  }

  while (true) {
    const { done, value } = await reader.read()
    if (done) break
    buffer += decoder.decode(value, { stream: true })
    const parts = buffer.split(/\r?\n\r?\n/)
    buffer = parts.pop() || ''
    for (const part of parts) {
      processBlock(part)
    }
  }

  if (buffer.trim()) {
    processBlock(buffer)
  }

  return finalResult
}

export const getChatHistory = async (videoId) => {
  const response = await apiClient.get(`/api/chat/history/${videoId}`)
  return response.data
}

export const getGeneralChatHistory = async () => {
  const response = await apiClient.get('/api/chat/history/general')
  return response.data
}

export const getTranscript = async (videoId) => {
  const response = await apiClient.get(`/api/videos/${videoId}/transcript`)
  return response.data
}

export const generateVideoNotes = async (videoId, includeKeyframes = true) => {
  const response = await apiClient.post(`/api/videos/${videoId}/notes`, null, {
    params: { include_keyframes: includeKeyframes },
    timeout: 120000,
  })
  return response.data
}

export const downloadVideoNotesPdf = async (videoId, payload = {}) => {
  const response = await apiClient.post(`/api/videos/${videoId}/notes/pdf`, payload, {
    responseType: 'blob',
    timeout: 120000,
  })
  return response.data
}

export const uploadChatReferences = async (files, videoId = null) => {
  const formData = new FormData()
  for (const file of files) {
    formData.append('files', file)
  }
  if (videoId) {
    formData.append('video_id', videoId)
  }
  const response = await apiClient.post('/api/chat/references/upload', formData, {
    headers: {
      'Content-Type': 'multipart/form-data',
    },
    timeout: 120000,
  })
  return response.data
}

export const getChatReferences = async (videoId = null) => {
  const response = await apiClient.get('/api/chat/references', {
    params: videoId ? { video_id: videoId } : {},
  })
  return response.data
}

export const deleteChatReference = async (refId) => {
  const response = await apiClient.delete(`/api/chat/references/${refId}`)
  return response.data
}

export const downloadTopicPdf = async (payload) => {
  const response = await apiClient.post('/api/chat/topic-pdf', payload, {
    responseType: 'blob',
    timeout: 120000,
  })
  return response.data
}

export default apiClient
