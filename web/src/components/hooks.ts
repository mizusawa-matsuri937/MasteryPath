import { useCallback, useEffect, useRef, useState } from 'react'
import { errorText, request } from '../api'

type Resource<T> = { key: string; value?: T; error?: string }

// A newly selected resource never renders the previous response, even for one frame.
export function useResource<T>(path: string | null) {
  const [state, setState] = useState<Resource<T>>({ key: '' })
  const [generation, setGeneration] = useState(0)
  const reload = useCallback(() => setGeneration(n => n + 1), [])
  const id = path + '|' + generation
  useEffect(() => {
    if (!path) return
    const controller = new AbortController()
    const { signal } = controller
    request<T>(path, { signal }).then(
      value => { if (!signal.aborted) setState({ key: id, value }) },
      error => { if (!signal.aborted) setState({ key: id, error: errorText(error) }) },
    )
    return () => controller.abort()
  }, [id, path])
  return {
    value: state.key === id ? state.value : undefined,
    error: state.key === id ? state.error : undefined,
    loading: !!path && state.key !== id,
    reload,
  }
}

export function useAction() {
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const inFlight = useRef(false)
  const run = async (action: () => Promise<void>) => {
    if (inFlight.current) return
    inFlight.current = true
    setBusy(true)
    setError('')
    try {
      await action()
    } catch (error) {
      setError(errorText(error))
    } finally {
      inFlight.current = false
      setBusy(false)
    }
  }
  return { error, setError, busy, run }
}

export function useLeaveGuard(active: boolean) {
  useEffect(() => {
    if (!active) return
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault()
      event.returnValue = true
    }
    window.addEventListener('beforeunload', warn)
    return () => window.removeEventListener('beforeunload', warn)
  }, [active])
}
