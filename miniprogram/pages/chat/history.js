const { api, key, problem } = require('../../components/study-kit/page')

// Native wx.request returns the SSE body as a complete string. Require an explicit
// terminal event, then read the persisted, permission-filtered turn. Never render
// partial deltas, unverified markers or an earlier question's attached card.
function completion(raw, pointId) {
  const frames = String(raw).split(/\r?\n\r?\n/)
  const incomplete = () => problem('回答中断，原问题已保留，请刷新核对或重发。')
  if (frames.pop().trim()) throw incomplete()
  let id
  for (const frame of frames) {
    const lines = frame.split(/\r?\n/)
    const name = lines.find(l => l.startsWith('event:'))
    if (!name) continue
    const event = name.slice(6).trim()
    let value
    try { value = JSON.parse(lines.filter(l => l.startsWith('data:')).map(l => l.slice(5)).join('\n')) }
    catch (_) { throw incomplete() }
    if (!value || typeof value !== 'object') throw incomplete()
    if (event === 'error') {
      if (['SESSION_REQUIRED', 'ACCESS_DENIED', 'SOURCE_UNAVAILABLE', 'ANSWER_RESTRICTED'].includes(value.code)) {
        throw Object.assign(problem(value.message || '授权状态已变化，请重新进入。'), { status: 403, code: value.code })
      }
      throw incomplete()
    }
    if (event === 'start') {
      if (id || value.pointId !== pointId) throw incomplete()
      id = key(value.questionId)
    } else if (!id) throw incomplete()
    else if (event === 'done') {
      if (!['COMPLETE', 'DEGRADED'].includes(value.status)) throw incomplete()
      return id
    } else if (!['delta', 'card', 'citation'].includes(event)) throw incomplete()
  }
  throw incomplete()
}

function position(item) {
  if (item.page) return '第 ' + item.page + ' 页'
  if (item.paragraph) {
    const end = item.endParagraph && item.endParagraph !== item.paragraph ? '–' + item.endParagraph : ''
    return '第 ' + item.paragraph + end + ' 段'
  }
  return '原始片段'
}

function turn(item) {
  const complete = ['COMPLETE', 'DEGRADED'].includes(item.status)
  return {
    id: item.questionId, question: item.question, date: api.stamp(item.createdAt), complete,
    answerId: complete ? item.answerId : '', text: complete ? item.text : '',
    notice: complete ? item.notice || '' : '上一轮回答未完成，可重发原问题。',
    method: { VECTOR: '向量检索', KEYWORD: '关键词检索', NONE: '' }[item.method] || '',
    citations: complete ? item.citations.map(row => ({
      id: row.citationId, number: row.number, versionId: row.versionId, chunkId: row.chunkId,
      title: row.name + ' · 版本 ' + row.versionNumber + ' · ' + position(row),
    })) : [],
    assignmentId: item.assignmentId || '', attemptId: item.attemptId || '',
    cardId: complete && item.card ? item.card.attemptId : '',
    cardTitle: complete && item.card ? item.card.stem : '',
  }
}

module.exports = { completion, turn, position }
