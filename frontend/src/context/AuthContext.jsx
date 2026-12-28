import { createContext, useContext, useEffect, useState } from 'react'
import {
  clearAuthToken,
  getAuthToken,
  getCurrentUser,
  loginUser,
  registerUser,
  setAuthToken,
} from '../services/api'

const AuthContext = createContext({
  user: null,
  loading: false,
  signIn: async () => {},
  signUp: async () => {},
  signOut: () => {},
})

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null)
  const [loading, setLoading] = useState(() => Boolean(getAuthToken()))

  useEffect(() => {
    const token = getAuthToken()
    if (!token) {
      setLoading(false)
      return
    }

    let active = true
    getCurrentUser()
      .then((data) => {
        if (active) {
          setUser(data.user || null)
        }
      })
      .catch(() => {
        clearAuthToken()
        if (active) {
          setUser(null)
        }
      })
      .finally(() => {
        if (active) {
          setLoading(false)
        }
      })

    return () => {
      active = false
    }
  }, [])

  const signIn = async (email, password) => {
    const data = await loginUser({ email, password })
    setAuthToken(data.access_token)
    setUser(data.user)
    return data
  }

  const signUp = async (fullName, email, password) => {
    const data = await registerUser({
      full_name: fullName,
      email,
      password,
    })
    setAuthToken(data.access_token)
    setUser(data.user)
    return data
  }

  const signOut = () => {
    clearAuthToken()
    setUser(null)
  }

  return (
    <AuthContext.Provider
      value={{
        user,
        loading,
        signIn,
        signUp,
        signOut,
      }}
    >
      {children}
    </AuthContext.Provider>
  )
}

export function useAuth() {
  return useContext(AuthContext)
}
