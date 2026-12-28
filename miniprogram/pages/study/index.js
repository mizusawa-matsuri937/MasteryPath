const { api, problem, go, key, studyPage } = require('../../components/study-kit/page')
const { catalog, courses, scopeEntry, preview, recommend, points } = require('../../components/study-kit/learning')

studyPage({
  batch: { paths: 30, classes: 30, points: 40, attempts: 20 },
  data: {
    paths: [], classes: [], course: false, name: '', scope: '', selected: null,
    points: [], history: false, attempts: [], suggestion: '', kind: 0,
    kinds: ['单选题', '简答题', '开放题'], editor: false, stem: '', reference: '',
  },
  async read(live) {
    const { scopeId, scopeType, pointId, history } = this.args
    if (!scopeId) {
      const [paths, classes] = await Promise.all([api.request('/paths'), courses()])
      return {
        history: history === '1', classes,
        paths: paths.items.map(p => ({
          id: p.id, title: p.topic, count: points(p, false).filter(row => row.active).length,
        })),
      }
    }
    const course = scopeType === 'course'
    const [meta, list] = await Promise.all([
      api.request((course ? '/courses/' : '/paths/') + key(scopeId)),
      course ? catalog(scopeId, true) : Promise.resolve(null),
    ])
    if (meta.id !== scopeId || (course && meta.role !== 'STUDENT')) {
      throw Object.assign(problem('请重新选择本人可学的课程或路径。'), { status: 403 })
    }
    const rows = list || points(meta, false)
    const selected = pointId ? scopeEntry(rows, pointId) : null
    const recommended = recommend(rows)
    const view = {
      scope: scopeId, course, history: history === '1', points: selected ? [] : rows,
      selected, name: course ? meta.name : meta.topic, suggestion: recommended ? recommended.id : '',
    }
    if (selected && live()) {
      const history = await api.request('/attempts', { data: { scopeId, pointId } })
      view.attempts = history.items
        .filter(entry => entry.card.scopeId === scopeId && entry.card.pointId === pointId)
        .map(entry => preview(entry.card, entry.feedback))
      Object.assign(view, this.draft)
    }
    return view
  },
  chooseClass(e) { this.choose(e.currentTarget.dataset.id, 'course') },
  choosePath(e) { this.choose(e.currentTarget.dataset.id, 'path') },
  choose(scopeId, scopeType) {
    go('study', { scopeId, scopeType, history: this.data.history ? '1' : '0' })
  },
  choosePoint(e) {
    go('study', {
      scopeId: this.data.scope, scopeType: this.data.course ? 'course' : 'path',
      pointId: e.currentTarget.dataset.id, history: this.data.history ? '1' : '0',
    })
  },
  assignments() { go('assignments', { courseId: this.data.scope }) },
  mistakes() {
    const args = { courseId: this.data.scope }
    if (this.data.selected) args.pointId = this.data.selected.id
    go('mistakes', args)
  },
  chat() {
    go('chat', { scopeId: this.data.scope, pointId: this.data.selected.id, scopeType: this.data.course ? 'course' : 'path' })
  },
  toggleHistory() { this.setData({ history: !this.data.history }) },
  changeKind(e) { this.setData({ kind: Number(e.detail.value) }) },
  edit() {
    this.draft.editor = !this.data.editor
    this.setData({ editor: this.draft.editor })
  },
  change(e) {
    const field = e.currentTarget.dataset.field
    this.draft[field] = e.detail.value
    this.setData({ [field]: e.detail.value })
  },
  start(e) {
    const { scope, selected, course, stem, reference, kind } = this.data
    const self = e.currentTarget.dataset.type === 'self'
    if (!selected || !selected.active || (self && course)) return
    if (self && (!stem.trim() || !reference.trim())) return this.setData({ error: '请填写题干和标准答案。' })
    return this.act(self ? '正在创建' : '正在出题', async live => {
      const card = self
        ? await api.send('/paths/' + key(scope) + '/cards', { kind: 'SHORT', stem, correctAnswer: reference, pointId: selected.id })
        : await api.send('/practice', { scopeId: scope, pointId: selected.id, kind: ['SINGLE', 'SHORT', 'OPEN'][kind] })
      if (!live()) return
      if (card.scopeId !== scope || card.pointId !== selected.id) throw problem('题卡范围已变化，请重新打开。')
      this.draft = {}
      go('attempt', { attemptId: key(card.attemptId) })
    })
  },
})
