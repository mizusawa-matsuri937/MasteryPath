import { createContext, useContext } from 'react'
import type { bootstrap } from './api'
import type { Library, Path } from './model'

export type WorkspaceData = Awaited<ReturnType<typeof bootstrap>>

type Workspace = WorkspaceData & {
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
