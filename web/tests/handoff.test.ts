import { expect, test } from 'vitest'
import web from '../../fixtures/m2/web.json'

test('M2 合成样例分别呈现引用、无命中、失败和未完成流', () => {
  expect(web.version).toBe('0.3')
  expect(web.withCitation.map(e => e.event)).toEqual(['start', 'delta', 'citation', 'card', 'done'])
  expect(web.withCitation[2].data).toMatchObject({ versionId: 'v1', page: 8, chunkId: 'c1' })
  expect(web.historical).toMatchObject({ historical: true, versionId: 'v1', page: 8 })
  expect(web.noMatch[0].data.retrieval).toBe('EMPTY')
  expect(web.noMatch.at(-1)?.data.notice).toContain('未引用资料')
  expect(web.unavailable[0].data.retrieval).toBe('UNAVAILABLE')
  expect(web.interrupted.at(-1)?.data.status).toBe('INCOMPLETE')
  expect(web.interrupted.at(-1)?.data.questionId).toBe(web.resend.retryOf)
})

test('M2 教练第 12 步仍有待答题卡，答错后 19:10 仅显示一次到期', () => {
  expect(web.coach).toMatchObject({ status: 'WAITING_ANSWER', stepCount: 12, consecutiveWrong: 2 })
  expect(web.coach.pendingCard.attemptId).toBe(web.afterSubmission.submit.attemptId)
  expect(web.coach.pendingCard).not.toHaveProperty('correctAnswer')
  expect(web.afterSubmission.coach).toMatchObject({ status: 'STOPPED', reason: 'THREE_WRONG', stepCount: 12 })
  expect(web.reviewsAt1909.items).toHaveLength(0)
  expect(web.reviewsAt1910.items).toHaveLength(1)
  expect(web.reviewsAt1910.items[0].dueAt).toBe(web.afterSubmission.feedback.dueAt)
})
