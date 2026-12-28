import { createContext, useContext } from 'react'
import type { bootstrap } from './api'
import type { Library, List, Path } from './model'
import type { useResource } from './components/hooks'
import type { Review } from './study/types'

export type WorkspaceData = Awaited<ReturnType<typeof bootstrap>>

type Workspace = WorkspaceData & {
  reviews: ReturnType<typeof useResource<List<Review>>>
  refreshStudy: (scopeId: string) => void
  updatePath: (path: Path) => void
  updateLibrary: (library: Library) => void
  removeLibrary: (id: string) => void
  newPath: (libraryId?: string) => void
  newLibrary: (onCreated?: (item: Library) => void) => void
  notify: (message: string, tone?: 'success' | 'error' | 'info') => void
}

export const WorkspaceContext = createContext<Workspace | null>(null)

export function useWorkspace() {
  const data = useContext(WorkspaceContext)
  if (!data) throw new Error('Workspace provider missing')
  return data
}
