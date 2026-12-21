import { useCallback } from 'react'
import { useSearchParams } from 'react-router-dom'

export function useList() {
  const [params, setParams] = useSearchParams()
  const update = useCallback((changes, replace = false) => {
    const next = new URLSearchParams(params)
    if (!('page' in changes)) next.delete('page')
    for (const [key, value] of Object.entries(changes)) {
      if (value) next.set(key, value)
      else next.delete(key)
    }
    setParams(next, { replace })
  }, [params, setParams])
  return { params, update, page: Number(params.get('page') || 1), reset: () => setParams({}) }
}
