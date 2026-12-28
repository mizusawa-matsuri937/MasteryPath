import { expect, test } from 'vitest'
import { courseHref, inviteNumber, inviteUrl, localTime } from '../src/courses/model'

test('a QR code carries only the preview code and keeps its leading zeroes', () => {
  expect(inviteNumber(' 000008 ')).toBe('000008')
  expect(inviteNumber(inviteUrl('001123'))).toBe('001123')
  expect(inviteNumber('https://example.invalid/#/courses/join?code=000001')).toBe('000001')
  expect(localTime('2026-12-30T19:50')).toBe('2026-12-30T19:50:00+08:00')
  expect(courseHref('a/b')).toBe('#/courses/a%2Fb/catalog')
})

test.each(['12345', 'ABCDE3', '课程 012345', '0134156', 'https://example.invalid/?code=012345',
  'https://example.invalid/#/courses/join?code=000001&code=000002', 'other:#/courses/join?code=123456',
])('rejects ambiguous or unrelated QR payloads', raw => {
  expect(inviteNumber(raw)).toBe('')
})
