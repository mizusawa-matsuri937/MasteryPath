import { expect, test, vi } from 'vitest'
import samples from '../../fixtures/m2/web.json'
import { askTutor, type Turn } from '../src/study/tutorStream'

const input = { scopeId: 'path-a', pointId: 'point-a', question: '调度器如何选择下一项任务？' }
function fakeStream(frames: { event: string; data: object }[]) {
  const raw = ': heartbeat\r\n\r\n' + frames.map(frame =>
    'event: ' + frame.event + '\r\ndata: ' + JSON.stringify(frame.data) + '\r\n\r\n').join('')
  const buffer = new TextEncoder().encode(raw)
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (let i = 0; i < buffer.length; i += 5) controller.enqueue(buffer.slice(i, i + 5))
      controller.close()
    },
  })
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(stream)))
}

test('SSE frames survive split Chinese code points and split CRLF boundaries', async () => {
  fakeStream(samples.withCitation)
  const turns: Turn[] = []
  await askTutor(input, new AbortController().signal, turn => turns.push(turn))
  expect(turns.at(-1)).toMatchObject({
    status: 'COMPLETE', questionId: 'q-1', answerId: 'answer-1',
    text: '从就绪队列中选出一项可以运行的任务。[1]',
    citations: [{ page: 8, versionId: 'v1' }], card: { attemptId: 'attempt-tutor' },
  })
})

test.each([{ frames: samples.interrupted }, { frames: samples.withCitation.slice(0,-1) }])('incomplete streams do not become history', async ({ frames }) => {
  fakeStream(frames)
  const turns: Turn[] = []
  await expect(askTutor(input, new AbortController().signal, turn => turns.push(turn))).rejects.toMatchObject({
    code: 'STREAM_INTERRUPTED',
  })
  expect(turns.some(turn => turn.status === 'COMPLETE')).toBe(false)
})

test('ignores a response for a different point before displaying any text', async () => {
  fakeStream(samples.withCitation)
  const publish = vi.fn()
  await expect(askTutor({ ...input, pointId: 'other' }, new AbortController().signal, publish)).rejects.toThrow()
  expect(publish).not.toHaveBeenCalled()
})
