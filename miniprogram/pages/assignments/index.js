const { api, go, key, problem, studyPage } = require('../../components/study-kit/page')
const { labels, results, courses, scopeEntry, assignmentTime } = require('../../components/study-kit/learning')
const phase = { UPCOMING: '尚未开始', OPEN: '进行中', CLOSED: '已截止' }

function summary(row) {
  return {
    id: row.id, title: row.title, status: row.status, phase: phase[row.status],
    start: api.stamp(row.startsAt), end: api.stamp(row.deadline), count: row.cardCount,
    answered: row.answeredCount, hint: row.hintMode, canSubmit: row.canSubmit && row.status === 'OPEN',
  }
}

function question(item, task, index) {
  const visible = item.canExplain && task.status !== 'UPCOMING' &&
    (task.status === 'CLOSED' || (!task.hintMode && !!item.feedback))
  return {
    number: index + 1, version: item.cardVersion, pointId: item.pointId, point: item.pointName, label: labels[item.kind],
    stem: item.stem, options: item.options, attemptId: item.card && item.card.attemptId,
    result: item.feedback ? results[item.feedback.result] : '', answer: item.feedback ? item.feedback.answer : '',
    reference: visible ? item.correctAnswer || '' : '', explanation: visible ? item.explanation || '' : '',
  }
}

studyPage({
  batch: { classes: 30, tasks: 20, questions: 5 },
  data: { classes: [], course: null, tasks: [], task: null, questions: [], extensions: [], checkIn: 0 },
  async read(live) {
    const { courseId, assignmentId } = this.args
    const classes = await courses()
    if (!courseId || !live()) return { classes }
    const course = scopeEntry(classes, courseId)
    if (!assignmentId) {
      const list = await api.request('/courses/' + key(courseId) + '/assignments')
      if (list.items.some(task => task.scopeId !== courseId)) throw problem('作业范围不一致，请重新进入。')
      const times = list.items.map(row => assignmentTime({ ...row, serverNow: list.serverNow })).filter(Boolean)
      return { course, tasks: list.items.map(summary), checkIn: Math.min(60000, ...times) }
    }
    const task = await api.request('/assignments/' + key(assignmentId))
    if (task.scopeId !== courseId || task.id !== assignmentId) throw problem('这份作业不属于当前班级。')
    return {
      course, task: summary(task), checkIn: Math.min(60000, assignmentTime(task) || 60000),
      questions: task.status === 'UPCOMING' ? [] : task.cards.map((item, index) => question(item, task, index)),
      extensions: task.extensions.map(ext => api.stamp(ext.previousDeadline) + ' → ' + api.stamp(ext.deadline)),
    }
  },
  afterRead() {
    if (this.data.checkIn) this.timer = setTimeout(() => this.refresh(), this.data.checkIn)
  },
  chooseClass(e) { go('assignments', { courseId: e.currentTarget.dataset.id }) },
  detail(e) { go('assignments', { courseId: this.args.courseId, assignmentId: e.currentTarget.dataset.id }) },
  enter(e) {
    const { task, questions } = this.data
    const item = questions[e.currentTarget.dataset.index]
    if (item.attemptId) return go('attempt', { attemptId: item.attemptId })
    if (!task.canSubmit) return
    return this.act('正在取题', async live => {
      const { card } = await api.send('/assignments/' + key(task.id) + '/attempts', { cardVersion: item.version })
      if (!live()) return
      if (!card || card.scopeId !== this.args.courseId || card.assignmentId !== task.id ||
        card.cardVersion !== item.version || card.pointId !== item.pointId) throw problem('题卡来源不一致，请刷新作业。')
      go('attempt', { attemptId: key(card.attemptId) })
    })
  },
  ask(e) {
    const item = this.data.questions[e.currentTarget.dataset.index]
    go('chat', {
      scopeType: 'course', scopeId: this.args.courseId, pointId: item.pointId,
      assignmentId: this.data.task.id, attemptId: item.attemptId,
    })
  },
})
