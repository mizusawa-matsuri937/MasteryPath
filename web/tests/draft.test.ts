import { expect, test } from 'vitest'
import fixture from '../../fixtures/m1.json'
import { blankModule, blankPoint, draftOf, move, payload, summarize } from '../src/paths/draft'
import type { Path } from '../src/model'

test('round-trip keeps revision and ids without mutating source or writing UI-only keys', () => {
  const path = fixture.http.saved.body as Path
  const draft = draftOf(path)
  draft.modules[0].points[0].name = '调度算法'
  draft.modules[0].points[0].active = false
  expect(path.modules[0].points[0].name).toBe('进程调度')
  expect(path.modules[0].points[0].active).toBe(true)
  const output = payload(draft)
  expect(output.modules[0].points[0]).toEqual({ id:'point-a', name:'调度算法', type:'概念', active:false })
  expect(output.modules[0].id).toBe('mod-a')
  expect(output.revision).toBe(2)
  expect(output).not.toHaveProperty('id')
  expect(summarize(path,draft)).toEqual(['“进程调度”改为“调度算法”','停用“调度算法”'])
})

test('empty path stays empty until the editor opens; new keys never escape to the server', () => {
  const path = fixture.http.create.body as Path
  expect(draftOf(path).modules).toEqual([])
  const draft = draftOf(path, true)
  draft.modules.push(blankModule())
  draft.modules[1].points.push(blankPoint())
  draft.modules = move(draft.modules, 1, -1)
  expect(draft.modules[0].points).toHaveLength(1)
  expect(move(draft.modules, 0, -1)).toBe(draft.modules)
  expect(JSON.stringify(payload(draft))).not.toContain('uiKey')
})
