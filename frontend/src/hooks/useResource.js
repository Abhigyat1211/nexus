import { useCallback, useEffect, useState } from 'react'
import { api } from '../api/session'

// Never render data from a previous URL, even before the cleanup effect runs.
export function useResource(url, revision = 0) {
  const [version, setVersion] = useState(0)
  const [result, setResult] = useState({})
  useEffect(() => {
    if (!url) return
    const controller = new AbortController()
    const save = value => {
      if (!controller.signal.aborted) setResult({ url, version, ...value })
    }
    api.get(url, { signal: controller.signal })
      .then(response => save({ data: response.data }))
      .catch(error => save({ error }))
    return () => controller.abort()
  }, [url, version, revision])
  const current = result.url === url && result.version === version
  return {
    data: current ? result.data : null,
    error: current ? result.error : null,
    loading: !current,
    reload: useCallback(() => setVersion(v => v + 1), []),
  }
}
