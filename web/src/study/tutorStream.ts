import { accessError, ApiError, transport } from '../api'
import type { Chunk } from '../model'
import type { Card, Feedback } from './types'

export type Ask = {
  scopeId: string; pointId: string; question: string; retryOf?: string
  assignmentId?: string; attemptId?: string
}

export type Citation = {
  citationId: string; number: number; libraryName: string; documentId: string
  name: string; versionNumber: number; versionId: string
} & Omit<Chunk, 'text'>

type Start = {
  questionId: string; pointId: string; topic: string
  method: 'VECTOR' | 'KEYWORD' | 'NONE'; retrieval: 'HIT' | 'EMPTY' | 'UNAVAILABLE'
}
type Done = { answerId?: string; status: 'COMPLETE' | 'DEGRADED'; notice?: string }
type Failed = { code: string; message: string; questionId?: string; status: 'INCOMPLETE' }

export type Turn = Start & {
  scopeId: string; question: string; createdAt?: string; text: string; answerId?: string
  status: 'COMPLETE' | 'DEGRADED' | 'INCOMPLETE' | 'STREAMING'
  citations: Citation[]; card?: Card; feedback?: Feedback | null; notice?: string; assignmentId?: string; attemptId?: string
}
type Message =
  | { event: 'start'; data: Start }
  | { event: 'delta'; data: { text: string } }
  | { event: 'citation'; data: Citation }
  | { event: 'card'; data: { card: Card } }
  | { event: 'done'; data: Done }
  | { event: 'error'; data: Failed }

function interrupted() {
  return new ApiError(502, 'STREAM_INTERRUPTED', '回答中断，原问题已保留。')
}
function parseFrame(frame: string): Message | null {
  const lines = frame.split(/\r?\n/)
  const event = lines.find(line => line.startsWith('event:'))?.slice(6).trim()
  const body = lines.filter(line => line.startsWith('data:')).map(line => line.slice(5)).join('\n')
  if (!event && !body) return null
  if (!event || !body) throw interrupted()
  const data = JSON.parse(body)
  if (!data || typeof data !== 'object') throw interrupted()
  return { event, data } as Message
}

// A byte chunk is not an SSE frame. Decode UTF-8 incrementally and carry partial delimiters.
export async function* events(stream: ReadableStream<Uint8Array>) {
  const reader = stream.getReader()
  const decoder = new TextDecoder('utf-8', { fatal: true })
  let pending = ''
  try {
    while (true) {
      const { done, value } = await reader.read()
      pending += decoder.decode(value, { stream: !done })
      const frames = pending.split(/\r?\n\r?\n/)
      pending = frames.pop() || ''
      for (const frame of frames) {
        const message = parseFrame(frame)
        if (message) yield message
      }
      if (done) break
    }
  } finally {
    await reader.cancel().catch(() => {})
    reader.releaseLock()
  }
}

export const redacted = (code: string) =>
  ['ACCESS_DENIED', 'SESSION_REQUIRED', 'SOURCE_UNAVAILABLE', 'ANSWER_RESTRICTED'].includes(code)
export function pendingTurn(ask: Ask): Turn {
  return {
    scopeId: ask.scopeId, pointId: ask.pointId, questionId: '', topic: '', question: ask.question,
    method: 'NONE', retrieval: 'EMPTY', text: '', status: 'STREAMING', citations: [],
  }
}

export async function askTutor(ask: Ask, signal: AbortSignal, publish: (turn: Turn) => void) {
  return transport('/tutor/ask', {
    method: 'POST', cache: 'no-store', credentials: 'same-origin', signal,
    headers: { 'Content-Type': 'application/json', Accept: 'text/event-stream' },
    body: JSON.stringify(ask),
  }, response => readStream(response, ask, signal, publish))
}

async function readStream(response: Response, ask: Ask, signal: AbortSignal, publish: (turn: Turn) => void) {
  if (!response.body) throw interrupted()
  let turn = pendingTurn(ask)
  for await (const { event, data } of events(response.body)) {
    if (signal.aborted) throw interrupted()
    if (event === 'error') throw accessError(502, data.code, data.message, '/tutor/ask')
    if (event === 'start') {
      if (data.pointId !== ask.pointId || turn.questionId || !data.questionId) throw interrupted()
      turn = { ...turn, ...data }
    } else if (!turn.questionId) throw interrupted()
    else if (event === 'delta' && typeof data.text === 'string') turn = { ...turn, text: turn.text + data.text }
    else if (event === 'citation') {
      if (!data.citationId || !data.chunkId || !data.versionId || !Number.isInteger(data.number)
        || data.number < 1 || data.number > 4 || turn.citations.some(c => c.number === data.number)) throw interrupted()
      turn = { ...turn, citations: [...turn.citations, data] }
    } else if (event === 'card') {
      if (data.card.scopeId !== ask.scopeId || data.card.pointId !== ask.pointId) throw interrupted()
      turn = { ...turn, card: data.card }
    } else if (event === 'done') {
      if (data.status !== 'COMPLETE' && data.status !== 'DEGRADED') throw interrupted()
      publish({ ...turn, ...data })
      return
    } else throw interrupted()
    publish(turn)
  }
  throw interrupted()
}
