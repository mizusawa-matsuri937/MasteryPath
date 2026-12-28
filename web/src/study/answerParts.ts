// Numeric brackets inside examples, formulae and links belong to the answer.
// A free-standing positive number is a reference candidate. Its target is
// resolved only against the server-verified citations after the stream ends.
export type AnswerPart =
  | { kind: 'text'; value: string }
  | { kind: 'literal'; value: string }
  | { kind: 'reference'; value: string; number: number }

const token = /```[\s\S]*?(?:```|$)|~~~[\s\S]*?(?:~~~|$)|``[^\n]*?``|`[^`\n]*`|\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$[^\n$]+?\$|https?:\/\/[^\s<>。，；！？、：）】》”’]+|!?\[[^\[\]\n]*\]\([^()\n]*\)|\[[1-9][0-9]*\]/g

export function answerParts(text: string): AnswerPart[] {
  const parts: AnswerPart[] = []
  let cursor = 0
  let referenceEnd = -1
  for (const match of text.matchAll(token)) {
    const value = match[0]
    const start = match.index
    if (start > cursor) parts.push({ kind: 'text', value: text.slice(cursor, start) })
    cursor = start + value.length
    if (/^\[[1-9][0-9]*\]$/.test(value)) {
      const before = text[start - 1] || ''
      const after = text[cursor] || ''
      const chained = before === ']' && start !== referenceEnd
      if (/[a-zA-Z0-9_)\\]/.test(before) || chained || after === ':' || (after === '[' && !/^\[[1-9][0-9]*\]/.test(text.slice(cursor)))) {
        parts.push({ kind: 'text', value })
      } else {
        referenceEnd = cursor
        parts.push({ kind: 'reference', value, number: Number(value.slice(1, -1)) })
      }
    } else {
      const literal = value.startsWith('`') || value.startsWith('~~~') || value.startsWith('http')
        || value.startsWith('[') || value.startsWith('!')
      parts.push({ kind: literal ? 'literal' : 'text', value })
    }
  }
  if (cursor < text.length) parts.push({ kind: 'text', value: text.slice(cursor) })
  return parts
}
