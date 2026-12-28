import type { ComponentType } from 'react'
import { ChartNoAxesCombined, NotebookTabs } from 'lucide-react'
import { featureView } from './features'
import type { StudyTab } from './model'

export function route(hash: string = location.hash) {
  const [address, params] = hash.replace(/^#\/?/, '').split('?')
  let parts: string[]
  try { parts = address.split('/').map(decodeURIComponent) }
  catch { parts = ['invalid'] }
  const [page, id = '', section = '', item = '', action = ''] = parts
  const rawTab = page === 'courses' ? action : item
  const tab: StudyTab = rawTab === 'practice' || rawTab === 'coach' ? rawTab : 'tutor'
  return { hash, page, id, section, item, tab, query: new URLSearchParams(params) }
}

export type Route = ReturnType<typeof route>
// Reports and mistakes can register independent top-level views without
// adding conditional branches to the account or classroom workspaces.
export type FeatureRoute = {
  page: string
  label: string
  Icon: ComponentType
  View: ComponentType<{ route: Route }>
  requiresAccount: boolean
}
export const features: FeatureRoute[] = [
  { page: 'mistakes', label: '错题本', Icon: NotebookTabs, View: featureView('mistakes', 'MistakesPage'), requiresAccount: true },
  { page: 'reports', label: '学习报告', Icon: ChartNoAxesCombined, View: featureView('reports', 'ReportsPage'), requiresAccount: true },
]
