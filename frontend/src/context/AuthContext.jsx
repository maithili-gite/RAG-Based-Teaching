import { createContext, useContext, useEffect, useState } from 'react'
import { isSupabaseAuthConfigured, supabase } from '../services/supabaseClient'

const AuthContext = createContext({
  user: null,
  session: null,
  loading: false,
  isConfigured: false,
  signInWithProvider: async () => {},
  signInWithEmail: async () => {},
  signUpWithEmail: async () => {},
  signOut: async () => {},
})

export function AuthProvider({ children }) {
  const [session, setSession] = useState(null)
  const [loading, setLoading] = useState(isSupabaseAuthConfigured)

  useEffect(() => {
    if (!supabase) return

    let active = true
    supabase.auth.getSession().then(({ data }) => {
      if (active) {
        setSession(data.session || null)
        setLoading(false)
      }
    })

    const { data: listener } = supabase.auth.onAuthStateChange((_event, nextSession) => {
      setSession(nextSession)
      setLoading(false)
    })

    return () => {
      active = false
      listener?.subscription?.unsubscribe()
    }
  }, [])

  const signInWithProvider = async (provider) => {
    if (!supabase) {
      throw new Error(
        'SSO requires VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY in your frontend environment.',
      )
    }
    const { error } = await supabase.auth.signInWithOAuth({
      provider,
      options: {
        redirectTo: `${window.location.origin}/dashboard`,
      },
    })
    if (error) throw error
  }

  const signInWithEmail = async (email, password) => {
    if (!supabase) {
      throw new Error(
        'Email authentication requires VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.',
      )
    }
    const { data, error } = await supabase.auth.signInWithPassword({
      email,
      password,
    })
    if (error) throw error
    return data
  }

  const signUpWithEmail = async (email, password, metadata = {}) => {
    if (!supabase) {
      throw new Error(
        'Account registration requires VITE_SUPABASE_URL and VITE_SUPABASE_ANON_KEY.',
      )
    }
    const { data, error } = await supabase.auth.signUp({
      email,
      password,
      options: { data: metadata },
    })
    if (error) throw error
    return data
  }

  const signOut = async () => {
    if (!supabase) return
    await supabase.auth.signOut()
  }

  return (
    <AuthContext.Provider
      value={{
        user: session?.user || null,
        session,
        loading,
        isConfigured: isSupabaseAuthConfigured,
        signInWithProvider,
        signInWithEmail,
        signUpWithEmail,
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
