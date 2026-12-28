const { api, go, key, problem, studyPage, RELOAD } = require('../../components/study-kit/page')
const { catalog, scopeEntry } = require('../../components/study-kit/learning')
const { completion, turn, position } = require('./history')

studyPage({
  data: {
    topic: '', course: false, active: false, assignment: false, turns: [], text: '', earlier: false,
    citation: null, reporting: '', reason: '', note: '',
  },
  async read() {
    const { scopeId, pointId, scopeType, assignmentId, attemptId } = this.args
    const course = scopeType === 'course'
    const [rows, history] = await Promise.all([
      catalog(scopeId, course), api.request('/tutor/history', { data: { scopeId, pointId: key(pointId) } }),
    ])
    const selected = scopeEntry(rows, pointId)
    const entries = history.items.filter(item => item.scopeId === scopeId && item.pointId === pointId &&
      (!assignmentId || assignmentId === item.assignmentId) && (!attemptId || attemptId === item.attemptId))
    const limit = this.limit || 12
    return {
      course, topic: selected.name, active: selected.active, assignment: !!assignmentId,
      text: this.draft.text || '', earlier: entries.length > limit, turns: entries.slice(-limit).reverse().map(turn),
    }
  },
  more() { this.limit = (this.limit || 12) + 12; this.refresh() },
  type(e) { this.draft.text = e.detail.value; this.setData({ text: this.draft.text }) },
  ask(e) {
    const source = e.currentTarget.dataset.retry
    const item = source && this.data.turns.find(t => t.id === source && !t.complete)
    const question = item ? item.question : this.data.text.trim()
    if (!this.data.active || (source && !item)) return
    if (!question) return this.setData({ error: '先写下想问的问题。' })
    const context = item || this.args
    const data = { scopeId: this.args.scopeId, pointId: this.args.pointId, question }
    if (context.assignmentId) data.assignmentId = context.assignmentId
    if (context.attemptId) data.attemptId = context.attemptId
    if (item) data.retryOf = item.id
    return this.act('导师正在整理回答…', async live => {
      this.setData({ citation: null, note: '' })
      const raw = await api.send('/tutor/ask', data)
      if (!live()) return
      completion(raw, data.pointId)
      if (!source) this.draft.text = ''
      return RELOAD
    })
  },
  cite(e) {
    const { index, number } = e.currentTarget.dataset
    const item = this.data.turns[index]
    const ref = item.citations.find(c => c.number === Number(number))
    if (!ref) return
    this.setData({ citation: null })
    return this.act('核对来源…', async () => {
      const value = await api.request('/tutor/citations/' + key(ref.id))
      if (!value.text || value.versionId !== ref.versionId || value.chunkId !== ref.chunkId || value.citationId !== ref.id) {
        throw problem('来源不可用。')
      }
      return {
        citation: {
          questionId: item.id, title: value.libraryName + ' · ' + value.name,
          location: (value.historical ? '历史版本 ' : '版本 ') + value.versionNumber + ' · ' + position(value),
          text: value.text,
        },
      }
    })
  },
  closeCitation() { this.setData({ citation: null }) },
  mistake(e) { go('mistakes', { courseId: this.args.scopeId, questionId: e.currentTarget.dataset.id }) },
  report(e) { this.setData({ reporting: e.currentTarget.dataset.id || '', reason: '', note: '' }) },
  reason(e) { this.setData({ reason: e.detail.value }) },
  submitReport() {
    const reason = this.data.reason.trim()
    if (!reason) return this.setData({ error: '请说明需要核对的内容。' })
    return this.act('发送报错…', async () => {
      await api.send('/feedback/report', { answerId: key(this.data.reporting), reason })
      return { reporting: '', reason: '', note: '报错已记录。' }
    })
  },
})
