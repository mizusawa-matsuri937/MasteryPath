const { api, key, go, problem, studyPage, modal, denied } = require('../../components/study-kit/page')
const { courses, catalog, scopeEntry, preview } = require('../../components/study-kit/learning')
const editor = require('./editor')
const photo = require('./photo')

studyPage({
  batch: { classes: 30, rows: 20, history: 10 },
  data: {
    mode: '', classes: [], course: null, rows: [], details: null, groups: [], group: 0, history: [], expanded: false,
    attempts: [], filters: ['全部错因'].concat(editor.causes), choices: [], filterPoint: 0, filterCause: 0,
    form: null, restricted: false, index: -1, pointName: '', causes: editor.causes, causeIndex: 0,
    suggestion: null, original: '', source: '', conflict: false,
  },
  async read(live) {
    const { courseId, mistakeId, questionId, attemptId, pointId, mode } = this.args
    const classes = await courses()
    if (!courseId || !live()) return { mode: 'pick', classes }
    const course = scopeEntry(classes, courseId)
    const detail = mistakeId ? '/mistakes/' + key(mistakeId) : ''
    if (detail && mode !== 'edit') {
      const item = await api.request(detail)
      if (item.scopeId !== courseId || item.mistakeId !== mistakeId) throw problem('错题不属于当前班级。')
      const { history, attempts, ...details } = item
      return {
        course, mode: 'detail', details, source: editor.sources[item.source],
        history: history.map(entry => ({ ...entry, time: api.stamp(entry.changedAt) })),
        attempts: attempts.filter(entry => entry.card.mistakeId === mistakeId)
          .map(entry => preview(entry.card, entry.feedback)),
      }
    }
    const list = await catalog(courseId, true)
    if (!live()) return
    if (mode === 'new' || mode === 'edit' || questionId || attemptId) {
      let input = {}
      if (detail) input = await api.request(detail)
      else if (questionId || attemptId) {
        const data = Object.assign({ scopeId: courseId }, editor.provenance(this.args))
        input = await api.request('/mistakes/source', { data })
      }
      if (!live()) return
      if ((input.scopeId && input.scopeId !== courseId) || (mistakeId && input.mistakeId !== mistakeId) ||
        (questionId && input.questionId !== questionId) || (attemptId && input.attemptId !== attemptId)) {
        throw problem('来源不匹配，请从原记录重新打开。')
      }
      const points = list.filter(p => p.active || (!!detail && p.id === input.pointId))
      const form = this.draft.form || editor.newDraft(input, pointId)
      this.draft.form = form
      this.collections.catalog = { data: points }
      return {
        mode: detail ? 'edit' : 'new', course, restricted: !!input.restricted,
        ...editor.choiceWindow(points, form.pointId, null, '选择知识点'),
        conflict: !!detail && input.revision !== form.revision,
        source: questionId ? '导师问题' : attemptId ? '题卡作答' : '',
        ...editor.present(form, points),
      }
    }
    this.collections.catalog = { data: list }
    const choices = editor.choiceWindow(list, pointId, this.filterGroup, '全部知识点')
    const filterCause = this.args.filterCause || 0
    const data = { scopeId: courseId }
    if (choices.filterPoint) data.pointId = pointId
    if (filterCause) data.cause = filterCause === 1 ? 'NONE' : editor.causes[filterCause - 1]
    const response = await api.request('/mistakes', { data })
    return {
      course, ...choices, filterCause, mode: 'list',
      rows: response.items.filter(i => i.scopeId === courseId).map(editor.row),
    }
  },
  chooseClass(e) { go('mistakes', { courseId: e.currentTarget.dataset.id }) },
  chooseGroup(e) {
    const group = Number(e.detail.value)
    if (this.data.mode === 'list') {
      this.filterGroup = group
      this.args.pointId = ''
      this.cursors.rows = 1
      return this.refresh()
    }
    this.setData(editor.choiceWindow(this.collections.catalog.data, this.data.form.pointId, group, '选择知识点'))
  },
  filter(e) {
    const index = Number(e.detail.value)
    if (e.currentTarget.dataset.type === 'point') this.args.pointId = this.data.choices[index].id
    else this.args.filterCause = index
    this.cursors.rows = 1
    this.refresh()
  },
  detail(e) { go('mistakes', { courseId: this.args.courseId, mistakeId: e.currentTarget.dataset.id }) },
  create() { go('mistakes', { courseId: this.args.courseId, mode: 'new', pointId: this.args.pointId }) },
  edit() { go('mistakes', { courseId: this.args.courseId, mode: 'edit', mistakeId: this.args.mistakeId }) },
  similar() { go('similar', { mistakeId: this.args.mistakeId }) },
  toggle() { this.setData({ expanded: !this.data.expanded }) },
  remove() {
    return this.act('确认删除', async live => {
      if (!await modal('删除错题？', '将撤销这道错题的练习，保留历史作答和个人复习安排。', '删除') || !live()) return
      await api.send('/mistakes/' + key(this.args.mistakeId), {}, 'DELETE')
      if (live()) wx.navigateBack()
    })
  },
  viewImage() {
    return this.act('读取原图', async live => {
      const local = await api.download('/mistakes/images/' + key(this.data.details.imageId))
      if (live()) wx.previewImage({ urls: [local] })
    })
  },
  update(patch) {
    const form = Object.assign({}, this.draft.form, patch)
    this.draft.form = form
    const points = this.collections.catalog.data
    const choices = Object.prototype.hasOwnProperty.call(patch, 'pointId')
      ? editor.choiceWindow(points, form.pointId, null, '选择知识点') : {}
    this.setData({ ...editor.present(form, points), ...choices, error: '', suggestion: null })
  },
  field(e) { this.update({ [e.currentTarget.dataset.field]: e.detail.value, ready: false }) },
  point(e) { this.update({ pointId: this.data.choices[Number(e.detail.value)].id }) },
  cause(e) {
    const i = Number(e.detail.value)
    this.update({ cause: i ? editor.causes[i] : null })
  },
  pick(e) {
    photo.pick(e.currentTarget.dataset.source, path => this.afterPicker(() => {
      this.act('处理图片', async live => {
        this.update({ photo: path, ready: false, canUpload: false, imageId: '', recognized: '', notice: '' })
        try {
          const output = await photo.prepare(this, path)
          if (live()) this.update({ photo: output, canUpload: true })
        } catch (_) {
          if (live()) this.update({ canUpload: false, notice: '图片未上传。可重新选择图片，或对照原图手动填写。' })
        }
      })
    }), () => this.afterPicker(() => this.setData({ error: '未获得照片，仍可手动录入题干和作答。' })))
  },
  zoom() { wx.previewImage({ urls: [this.data.form.photo] }) },
  detach() { this.update({ photo: '', imageId: '', recognized: '', notice: '', canUpload: false }) },
  ocr() {
    const { photo: path, canUpload } = this.data.form
    if (!canUpload || !path) return
    return this.act('识别中', async live => {
      try {
        const response = await photo.recognize(this.args.courseId, path, live, imageId => {
          if (live() && imageId && this.draft.form.photo === path && !this.draft.form.imageId) {
            this.update({ imageId, canUpload: false })
          }
        })
        if (!live()) return
        const typed = this.draft.form.stem.trim()
        const text = response.code === 'OK' ? (response.text || '').trim() : ''
        this.update({
          imageId: response.imageId || '', ready: false, canUpload: !response.imageId,
          stem: typed ? this.draft.form.stem : text.slice(0, 4000),
          recognized: typed ? text : '',
          notice: response.notice || (text ? '请对照图片校对题干和作答。' : '未能识别文字，请手动填写。'),
        })
      } catch (error) {
        if (denied(error)) throw error
        if (live()) this.update({ notice: '上传未完成。已保留原图和输入，可重试或继续手动录入。' })
      }
    })
  },
  useText() { this.update({ stem: this.data.form.recognized.slice(0, 4000), recognized: '', ready: false }) },
  checked() {
    try {
      editor.checked(this.data.form)
      this.update({ ready: true })
    } catch (error) { this.setData({ error: api.errorText(error) }) }
  },
  suggest() {
    if (!this.data.form.ready) return
    return this.act('正在分析', async live => {
      const body = editor.suggestBody(this.args, this.data.form)
      const result = await api.send('/mistakes/suggest', body)
      if (!live()) return
      const point = this.collections.catalog.data.find(p => p.id === result.pointId)
      const cause = editor.causes.includes(result.cause) ? result.cause : ''
      if (!point && !cause) return { error: result.notice || '暂时没有建议，请手动选择。' }
      return { suggestion: { id: point ? point.id : '', name: point ? point.name : '', cause } }
    })
  },
  apply() {
    const { suggestion, form } = this.data
    this.update({ pointId: suggestion.id || form.pointId, cause: suggestion.cause || form.cause })
  },
  reloadEdit() {
    this.draft = {}
    this.refresh()
  },
  save() {
    if (this.data.conflict) return
    return this.act('正在保存', async live => {
      const { form } = this.data
      const body = editor.saveBody(this.args, form, this.collections.catalog.data)
      const { courseId, mistakeId } = this.args
      if (form.photo && !form.imageId && !await modal('只保存文字？', '这张照片尚未上传。可返回确认上传，或只保存校对后的文字。', '保存文字')) return
      if (!live()) return
      try {
        const item = mistakeId
          ? await api.send('/mistakes/' + key(mistakeId), body, 'PUT')
          : await api.send('/mistakes', body)
        if (!live()) return
        if (item.scopeId !== courseId || (mistakeId && item.mistakeId !== mistakeId)) throw problem('未确认保存，请刷新核对。')
        this.draft = {}
        if (mistakeId) wx.navigateBack()
        else go('mistakes', { courseId, mistakeId: key(item.mistakeId) }, true)
      } catch (error) {
        if (error.code === 'REVISION_CONFLICT') return { conflict: true }
        throw error
      }
    })
  },
})
