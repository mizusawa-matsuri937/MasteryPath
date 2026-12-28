import type { Module, Path, PathFields, Point } from '../model'

export type DraftPoint = Omit<Point, 'id'> & { id?: string; uiKey: string }
export type DraftModule = Omit<Module, 'id' | 'points'> & { id?: string; uiKey: string; points: DraftPoint[] }
export type Draft = PathFields & { revision: number; modules: DraftModule[] }
let sequence = 0
const nextKey = () => 'unsaved-' + (++sequence)

export const blankModule = (): DraftModule => ({ uiKey: nextKey(), title: '', points: [] })
export const blankPoint = (): DraftPoint => ({ uiKey: nextKey(), name: '', type: '概念', active: true })

export function draftOf(path: Path, startMap = false): Draft {
  const modules = path.modules.map(m => ({
    ...m, uiKey: m.id, points: m.points.map(p => ({ ...p, uiKey: p.id })),
  }))
  return {
    topic: path.topic, goal: path.goal, libraryIds: path.libraryIds, revision: path.revision,
    modules: !modules.length && startMap ? [blankModule()] : modules,
  }
}

// Whitelist writeable fields. Never re-send progress snapshots or client-only keys.
export function payload({ revision, topic, goal, libraryIds, modules }: Draft) {
  return {
    revision, topic: topic.trim(), goal: goal.trim(), libraryIds,
    modules: modules.map(m => ({
      id: m.id, title: m.title.trim(),
      points: m.points.map(p => ({ id: p.id, type: p.type, name: p.name.trim(), active: p.active })),
    })),
  }
}

export function move<T>(values: T[], index: number, step: -1 | 1): T[] {
  if (index < 0 || index >= values.length || index + step < 0 || index + step >= values.length) return values
  const next = [...values]
  next.splice(index + step, 0, ...next.splice(index, 1))
  return next
}

export function summarize(path: Path, draft: Draft) {
  const changes: string[] = []
  const modules = new Map(path.modules.map((m, i) => [m.id, { ...m, index: i }]))
  const points = new Map(path.modules.flatMap(m => m.points.map((p, i) => [p.id, { ...p, index: i }] as const)))
  let reordered = false
  for (const [i, m] of draft.modules.entries()) {
    const old = m.id && modules.get(m.id)
    if (!old) changes.push('新增模块“' + (m.title || '未命名') + '”')
    else {
      if (old.title !== m.title) changes.push('模块“' + old.title + '”改为“' + m.title + '”')
      if (old.index !== i) reordered = true
      modules.delete(old.id)
    }
    for (const [j, point] of m.points.entries()) {
      const prior = point.id && points.get(point.id)
      if (!prior) changes.push('新增知识点“' + (point.name || '未命名') + '”')
      else {
        if (prior.name !== point.name) changes.push('“' + prior.name + '”改为“' + point.name + '”')
        if (prior.index !== j) reordered = true
        if (prior.type !== point.type) changes.push('“' + point.name + '”类型改为' + point.type)
        if (prior.active !== point.active) changes.push((point.active ? '恢复' : '停用') + '“' + point.name + '”')
      }
    }
  }
  for (const m of modules.values()) changes.push('移除模块“' + m.title + '”')
  if (reordered) changes.push('调整学习顺序')
  return changes
}
