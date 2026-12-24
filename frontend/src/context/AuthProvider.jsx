import { createContext, useContext, useEffect, useSyncExternalStore } from 'react'
import { useLocation } from 'react-router-dom'
import { getSession, initialize, subscribe } from '../api/session'

const Auth = createContext(null)
export const useAuth = () => useContext(Auth)

export function AuthProvider({ children }) {
  const session = useSyncExternalStore(subscribe, getSession)
  const demo = useLocation().pathname === '/demo'
  useEffect(() => { if (!demo) initialize() }, [demo])
  return <Auth.Provider value={session}>{children}</Auth.Provider>
}
