import type { ReactNode } from 'react'

export type CardKind = 'SINGLE' | 'SHORT' | 'OPEN'
export type CardSource = 'TUTOR' | 'COACH' | 'REVIEW' | 'ASSIGNMENT' | 'SIMILAR' | 'SELF'
export interface Card {
  attemptId: string
  scopeId: string
  pointId: string
  cardVersion: string
  source: CardSource
  origin?: 'AI' | 'SELF' | 'TEACHER'
  kind: CardKind
  stem: string
  options: { label: string; text: string }[]
  createdAt?: string
  assignmentId?: string
  mistakeId?: string
  runId?: string
  parentAttemptId?: string
  status?: 'ACTIVE' | 'REPORTED' | 'RETIRED'
}

export interface Feedback {
  attemptId: string
  result: 'correct' | 'incorrect' | 'ungraded'
  answer: string
  mastery: number | null
  mastered?: boolean
  dueAt: string | null
  savedAt?: string
  correctAnswer?: string
  explanation?: string
  direction?: string
}

export type Attempt = { card: Card; feedback: Feedback | null }
export interface CardCallbacks {
  courseId?: string
  onAnswered: (feedback: Feedback) => void
  onReport: (attemptId: string) => void
}
export interface CardProps extends CardCallbacks {
  card: Card
  feedback?: Feedback | null
  readOnly?: boolean
  allowRetry?: boolean
  footer?: ReactNode
  drafts?: Map<string, string>
}
export interface PracticeProps extends CardCallbacks {
  scopeId: string
  pointId: string
  pointName: string
  canCreateSelf: boolean
  readOnly?: boolean
}

export interface Review {
  roundId: string
  scopeKind: 'PATH' | 'COURSE'
  scopeId: string
  scopeName: string
  pointId: string
  pointName: string
  dueAt: string
  overdue: boolean
  mastery: number
}

export function percentage(mastery?: number | null) {
  return mastery == null ? '未评定' : Math.round(mastery * 100) + '%'
}
const beijing = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', hourCycle: 'h23',
})
export function formatTime(iso?: string | null) {
  return iso ? beijing.format(new Date(iso)) : ''
}
