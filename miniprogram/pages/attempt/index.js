const { api, go, key, problem, studyPage, RELOAD, denied } = require('../../components/study-kit/page')
const { labels, origins, results, score, sources, courses, assignmentTime } = require('../../components/study-kit/learning')

function feedback(card, value, limited) {
  if (!value) return null
  if (value.attemptId !== card.attemptId || !results[value.result]) throw problem('未取回本轮作答，请刷新。')
  return {
    result: value.result, label: results[value.result], answer: value.answer,
    saved: api.stamp(value.savedAt), due: value.dueAt ? api.stamp(value.dueAt) : '',
    score: score(value.mastery), mastered: value.mastered, direction: value.direction || '',
    correct: limited ? '' : value.correctAnswer || '', explanation: limited ? '' : value.explanation || '',
  }
}

studyPage({
  data: {
    card: null, result: null, answer: '', origin: '', source: '', kind: '', course: false,
    locked: false, limited: false, recovery: '', dueCount: null, task: '', deadline: '', checkIn: 0,
    reason: '', report: false,
  },
  async read(live) {
    const id = key(this.args.attemptId)
    const [attempt, classes] = await Promise.all([api.request('/attempts/' + id), courses()])
    const { card } = attempt
    if (!card || card.attemptId !== id) throw problem('未取回当前题卡。')
    const view = {
      card, origin: origins[card.origin] || '', source: sources[card.source], kind: labels[card.kind],
      course: classes.some(c => c.id === card.scopeId), locked: card.status !== 'ACTIVE',
    }
    if (card.source === 'ASSIGNMENT' && live()) {
      const task = await api.request('/assignments/' + key(card.assignmentId))
      if (task.scopeId !== card.scopeId || task.id !== card.assignmentId) throw problem('请从对应的课程重新打开作业。')
      view.locked = view.locked || !task.canSubmit || task.status !== 'OPEN'
      view.limited = task.hintMode && task.status !== 'CLOSED'
      view.deadline = api.stamp(task.deadline)
      view.task = task.title
      view.checkIn = assignmentTime(task)
    }
    view.result = feedback(card, attempt.feedback, view.limited)
    view.answer = view.result ? view.result.answer : this.draft.answer || ''
    if (live() && (view.result || view.locked)) this.draft = {}
    return view
  },
  afterRead() {
    const delay = this.data.checkIn
    if (delay && delay < 2147483647) this.timer = setTimeout(() => this.refresh(), delay)
  },
  input(e) {
    if (this.data.result || this.data.busy || this.data.recovery || this.data.locked) return
    this.draft.answer = e.detail.value
    this.setData({ answer: this.draft.answer, error: '' })
  },
  submit() {
    const { card, answer, result, locked, recovery, limited } = this.data
    if (!card || result || locked || recovery === 'conflict') return
    if (!answer.trim()) return this.setData({ error: '请选择选项或填写答案。' })
    return this.act('提交中', async live => {
      let saved
      try {
        saved = feedback(card, await api.send('/attempts/submit', { attemptId: card.attemptId, answer }), limited)
        if (!saved) throw problem('未收到反馈。')
      } catch (error) {
        if (denied(error)) throw error
        if (error.code === 'ATTEMPT_CONFLICT') {
          return { recovery: 'conflict', error: '这轮已有其他作答。请先取回，原答不会被覆盖。' }
        }
        if (!error.status || error.status >= 500) {
          return { recovery: 'unknown', error: '暂未收到保存确认。可取回结果，或按原标识重发相同答案。' }
        }
        if (error.code === 'SUBMISSION_CLOSED') return { locked: true, error: api.errorText(error) }
        throw error
      }
      if (!live()) return
      this.draft = {}
      this.setData({ result: saved, answer: saved.answer, recovery: '' })
      // A refresh outage must not turn a committed answer into a pending submission.
      try {
        const list = await api.request('/reviews')
        if (!live()) return
        api.updateBadge(list.items)
        return { dueCount: list.items.length }
      } catch (error) {
        if (denied(error)) throw error
        return { error: '本轮已保存，复习清单暂未刷新。' }
      }
    })
  },
  retry() {
    const { card, result, locked } = this.data
    if (!result || locked) return
    return this.act('准备新一轮', async live => {
      const next = await api.send('/attempts/' + key(card.attemptId) + '/retry')
      if (!live()) return
      if (next.attemptId === card.attemptId || next.scopeId !== card.scopeId || next.pointId !== card.pointId ||
        next.assignmentId !== card.assignmentId || next.mistakeId !== card.mistakeId) throw problem('未获得一轮新的练习。')
      go('attempt', { attemptId: key(next.attemptId) }, true)
    })
  },
  ask() {
    const { card, course } = this.data
    go('chat', { scopeId: card.scopeId, pointId: card.pointId, scopeType: course ? 'course' : 'path',
      attemptId: card.attemptId, assignmentId: card.assignmentId })
  },
  mistake() {
    const { card } = this.data
    go('mistakes', { courseId: card.scopeId, attemptId: card.attemptId })
  },
  toggleReport() { this.setData({ report: !this.data.report }) },
  reason(e) { this.setData({ reason: e.detail.value }) },
  sendReport() {
    const reason = this.data.reason.trim()
    if (!reason) return this.setData({ error: '请说明需要核对的内容。' })
    return this.act('正在报错', async live => {
      await api.send('/feedback/report', { attemptId: this.data.card.attemptId, reason })
      if (!live()) return
      wx.showToast({ title: '报错已记录', icon: 'none' })
      return RELOAD
    })
  },
})
