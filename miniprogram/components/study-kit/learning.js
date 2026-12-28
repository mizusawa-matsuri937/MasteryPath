const { api, problem, key } = require('./page')
const labels = { SINGLE: '单选题', SHORT: '简答题', OPEN: '开放题' }
const results = { correct: '回答正确', incorrect: '回答错误', ungraded: '未判分' }
const sources = {
  TUTOR: '学习导师', COACH: '教练练习', REVIEW: '到期复习',
  ASSIGNMENT: '课程作业', SIMILAR: '同类题', SELF: '自测题',
}
const origins = { TEACHER: '教师题库', AI: 'AI 生成，仅供参考', SELF: '个人自测' }

function score(value) {
  return typeof value === 'number' ? api.percent(value) : '未判分'
}

function preview(card, feedback) {
  return {
    id: card.attemptId, title: card.stem.slice(0, 100),
    status: feedback ? results[feedback.result] : card.status === 'ACTIVE' ? '待作答' : '已停用',
    kind: labels[card.kind], origin: origins[card.origin], source: sources[card.source],
    date: card.createdAt ? api.stamp(card.createdAt) : '',
  }
}

async function courses() {
  const list = await api.request('/courses')
  return list.items.filter(i => i.role === 'STUDENT').map(i => ({
    id: i.id, title: i.name + ' · ' + i.term, name: i.name, term: i.term, teacher: i.teacherName || '',
  }))
}

function scopeEntry(list, id) {
  const selected = list.find(item => item.id === id)
  if (!selected) throw Object.assign(problem('当前学习范围不可访问，请重新选择。'), { status: 403 })
  return selected
}

function points(tree, course) {
  const sections = []
  if (course) tree.chapters.forEach(chapter => chapter.sections.forEach(section => {
    sections.push({ title: chapter.title + ' / ' + section.title, points: section.points })
  }))
  else sections.push(...tree.modules)
  const rows = []
  sections.forEach(section => section.points.forEach(p => {
    rows.push({
      id: p.id, name: p.name, section: section.title, type: p.type,
      label: section.title + ' · ' + p.name,
      active: !!p.active, mastery: p.mastery, score: score(p.mastery), mastered: !!p.mastered,
      due: p.dueAt ? api.stamp(p.dueAt) : '',
    })
  }))
  return rows
}

function recommend(list) {
  return list.reduce((best, row) => {
    if (!row.active || row.mastered) return best
    return !best || (row.mastery || 0) < (best.mastery || 0) ? row : best
  }, null)
}

async function catalog(scopeId, course) {
  const path = course ? '/courses/' + key(scopeId) + '/catalog' : '/paths/' + key(scopeId)
  return points(await api.request(path), course)
}

function invitation(raw) {
  const text = String(raw || '').trim()
  if (/^\d{6}$/.test(text)) return text
  // Parse the official Web invitation route, never open arbitrary scanned URLs.
  const route = text.match(/^https?:\/\/[^#\s]+#\/courses\/join\?([^#]+)$/)
  if (!route) return ''
  const codes = route[1].split('&').filter(p => p.startsWith('code='))
  if (codes.length !== 1 || !/^code=\d{6}$/.test(codes[0])) return ''
  return codes[0].slice(5)
}

function assignmentTime(value) {
  if (value.status === 'CLOSED') return null
  const boundary = value.status === 'UPCOMING' ? value.startsAt : value.deadline
  const delay = Date.parse(boundary) - Date.parse(value.serverNow)
  return Number.isFinite(delay) && delay > 0 ? delay + 300 : null
}

module.exports = { labels, results, sources, origins, score, preview, courses, scopeEntry, points,
  recommend, catalog, invitation, assignmentTime }
