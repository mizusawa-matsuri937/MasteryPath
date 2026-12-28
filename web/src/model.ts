export const pointTypes = ['概念', '记忆', '流程', '设计'] as const
export type PointType = typeof pointTypes[number]
export type Point = { id: string; name: string; type: PointType; active: boolean
  mastery?: number | null; dueAt?: string | null; roundId?: string | null; mastered?: boolean
}
export type Module = { id: string; title: string; points: Point[] }
export type PathFields = { topic: string; goal: string; libraryIds: string[] }
export type Path = PathFields & {
  id: string
  revision: number
  status?: 'DRAFT' | 'ACTIVE'
  createdAt?: string
  modules: Module[]
}
export type Library = { id: string; name: string; courseId?: string | null; canManage?: boolean }
export type VersionStatus =
  | 'PROCESSING' | 'NEEDS_OCR' | 'PENDING_INDEX' | 'READY'
  | 'ARCHIVED' | 'FAILED' | 'SUPERSEDED'
export type Version = {
  documentId: string
  versionId: string
  name: string
  versionNumber?: number
  status: VersionStatus
  createdAt?: string
  code?: string
  message?: string
}
export type Material = {
  documentId: string
  name: string
  activeVersionId: string | null
  activeVersionNumber?: number
  candidate: Version | null
}
export type Chunk = {
  chunkId: string
  text: string
  page?: number | null
  paragraph?: number | null
  endParagraph?: number | null
}
export type Hit = Chunk & { documentId: string; versionId: string; libraryId: string }
export type SearchResult = { method: 'VECTOR' | 'KEYWORD'; hits: Hit[] }
export type List<T> = { items: T[] }

export const activePoints = (path: Path) => path.modules.flatMap(m => m.points.filter(p => p.active))
export const pathHref = (id: string) => '#/paths/' + encodeURIComponent(id)
export const libraryHref = (id: string) => '#/libraries/' + encodeURIComponent(id)
export const formatDate = (iso?: string) => iso && new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: 'short', day: 'numeric',
}).format(new Date(iso))

export function recommendedPoint(path: Path) {
  return activePoints(path).reduce<Point | undefined>((best, point) =>
    point.mastered || (best && (point.mastery ?? 0) >= (best.mastery ?? 0)) ? best : point, undefined)
}

export const studyTabs = { tutor: 'AI 导师', coach: '学习教练', practice: '题卡练习' } as const
export type StudyTab = keyof typeof studyTabs
export const studyHref = (scopeId: string, pointId: string, tab: StudyTab = 'tutor') =>
  '#/learn/' + encodeURIComponent(scopeId) + '/' + encodeURIComponent(pointId) + '/' + tab
