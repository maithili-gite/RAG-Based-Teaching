import { Routes, Route, Navigate } from 'react-router-dom'
import AppLayout from './components/Layout/AppLayout'
import HomePage from './pages/HomePage/HomePage'
import DashboardPage from './pages/DashboardPage/DashboardPage'
import UploadPage from './pages/UploadPage/UploadPage'
import MyVideosPage from './pages/MyVideosPage/MyVideosPage'
import ChatPage from './pages/ChatPage/ChatPage'
import TranscriptPage from './pages/TranscriptPage/TranscriptPage'
import SettingsPage from './pages/SettingsPage/SettingsPage'
import LoginPage from './pages/AuthPages/LoginPage'
import SignupPage from './pages/AuthPages/SignupPage'

function App() {
  return (
    <Routes>
      <Route path="/" element={<HomePage />} />
      <Route path="/login" element={<LoginPage />} />
      <Route path="/signup" element={<SignupPage />} />
      <Route
        path="/dashboard"
        element={
          <AppLayout>
            <DashboardPage />
          </AppLayout>
        }
      />
      <Route
        path="/upload"
        element={
          <AppLayout>
            <UploadPage />
          </AppLayout>
        }
      />
      <Route
        path="/videos"
        element={
          <AppLayout>
            <MyVideosPage />
          </AppLayout>
        }
      />
      <Route
        path="/chat"
        element={
          <AppLayout>
            <ChatPage />
          </AppLayout>
        }
      />
      <Route
        path="/transcript"
        element={
          <AppLayout>
            <TranscriptPage />
          </AppLayout>
        }
      />
      <Route
        path="/settings"
        element={
          <AppLayout>
            <SettingsPage />
          </AppLayout>
        }
      />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  )
}

export default App
