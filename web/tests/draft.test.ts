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

import { fromProposal } from '../src/paths/draft'
import { recommendedPoint } from '../src/model'
import data from '../../fixtures/m2/learning.json'
import type { Proposal } from '../src/paths/draft'

test('confirmed proposals cannot erase old points or smuggle another scope id', () => {
  const path = fixture.http.saved.body as Path
  const proposal = structuredClone(data.map.response) as Proposal
  const original = JSON.stringify(path)
  let adjusted = fromProposal(path, proposal)
  expect(adjusted.modules.at(-1)?.points[0]).toMatchObject({ id: 'point-a', active: false })
  expect(JSON.stringify(path)).toBe(original)
  proposal.modules[0].id = 'mod-a'
  proposal.modules[0].points[0].id = 'point-a'
  adjusted = fromProposal(path, proposal)
  expect(adjusted.modules).toHaveLength(3)
  expect(adjusted.modules[0].points[0]).toMatchObject({ id: 'point-a', active: true })
  expect(() => fromProposal(path, { ...proposal, scopeId: 'another' })).toThrow()
  expect(() => fromProposal(path, { ...proposal, revision: 3 })).toThrow()
  proposal.modules[1].points[0].id = 'point-a'
  expect(() => fromProposal(path, proposal)).toThrow()
})

test('lowest unmastered point defaults to first tied item, mastered paths require selection', () => {
  const path = structuredClone(fixture.http.saved.body) as Path
  const points = path.modules[0].points
  points[0].mastery = .6
  points.push({ ...points[0], id: 'b', mastery: null }, { ...points[0], id: 'c', mastery: 0 })
  expect(recommendedPoint(path)?.id).toBe('b')
  points[1].active = false
  expect(recommendedPoint(path)?.id).toBe('c')
  points.forEach(p => { p.mastered = true })
  expect(recommendedPoint(path)).toBeUndefined()
})
