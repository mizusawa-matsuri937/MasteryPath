const { api, key, problem } = require('../../components/study-kit/page')
const causes = ['暂不归类', '概念不清', '公式记错', '计算失误', '审题不清', '方法不会']
const sources = { MANUAL: '手动录入', PHOTO: '照片', QUESTION: '导师问题', ATTEMPT: '题卡作答' }

function newDraft(item, pointId) {
  // Convenience key for retries only. The server always checks owner and request body.
  return {
    clientId: 'mini-' + Date.now().toString(36) + '-' + Math.random().toString(36).slice(2),
    stem: item.stem || '', answer: item.answer || '', pointId: item.pointId || pointId || '',
    cause: item.cause || null, imageId: item.imageId || '', photo: '', ready: false, recognized: '',
    revision: item.revision || 0, notice: '',
  }
}

function provenance(args) {
  if (args.questionId) return { questionId: key(args.questionId) }
  if (args.attemptId) return { attemptId: key(args.attemptId) }
  return {}
}

function checked(form) {
  if (!form.stem.trim() || !form.answer.trim()) throw problem('请填写题干和自己的作答，再继续校对。')
  return { stem: form.stem.trim(), answer: form.answer.trim() }
}

function suggestBody(args, form) {
  const payload = Object.assign({ scopeId: key(args.courseId) }, checked(form), provenance(args))
  if (form.pointId) payload.pointId = key(form.pointId)
  return payload
}

function saveBody(args, form, available) {
  if (!form.ready) throw problem('请先校对原题与作答。')
  if (!form.pointId || !available.some(p => p.id === form.pointId)) throw problem('请选择本班的知识点。')
  const payload = Object.assign(checked(form), { pointId: key(form.pointId), cause: form.cause })
  if (args.mistakeId) return { ...payload, revision: form.revision }
  const extra = { scopeId: key(args.courseId), clientId: form.clientId }
  if (form.imageId) extra.imageId = form.imageId
  return Object.assign(payload, provenance(args), extra)
}

function row(item) {
  return {
    id: item.mistakeId, stem: item.stem.slice(0, 140), point: item.pointName, cause: item.cause || causes[0],
    round: item.round, date: api.stamp(item.confirmedAt), restricted: item.restricted,
  }
}

// The service allows 5,000 points. Only send one picker group to the view at a time.
function choiceWindow(points, value, requested, emptyLabel) {
  const size = 50
  const groups = []
  for (let n = 0; n < points.length; n += size) groups.push((n + 1) + '–' + Math.min(points.length, n + size))
  const selected = points.findIndex(p => p.id === value)
  const group = requested == null ? Math.floor(Math.max(0, selected) / size) : requested
  const rows = points.slice(group * size, group * size + size).map(p => ({ id: p.id, label: p.label }))
  const choices = [{ id: '', label: emptyLabel }].concat(rows)
  return { groups, group, choices, filterPoint: Math.max(0, choices.findIndex(p => p.id === value)) }
}

function present(form, points) {
  const index = points.findIndex(p => p.id === form.pointId)
  return { form, index, pointName: index < 0 ? '选择知识点' : points[index].label, causeIndex: Math.max(0, causes.indexOf(form.cause)) }
}

module.exports = { choiceWindow, causes, sources, newDraft, provenance, checked, suggestBody, saveBody, row, present }
