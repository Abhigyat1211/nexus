import { createContext, useContext, useEffect, useSyncExternalStore } from 'react'
import { getSession, initialize, subscribe } from '../api/session'

const Auth = createContext(null)
export const useAuth = () => useContext(Auth)

export function AuthProvider({ children }) {
  const session = useSyncExternalStore(subscribe, getSession)
  useEffect(() => { initialize() }, [])
  return <Auth.Provider value={session}>{children}</Auth.Provider>
}
