const { stamp, percent, url } = require('./api')

// Both tabs display the same service-side order and overdue flag. Client time is
// only used to initialize the picker; it never releases a question or marks it due.
function section(list, cursor = 0) {
  const total = list.length
  const pageCount = Math.max(1, Math.ceil(total / 20))
  const pageIndex = Math.max(0, Math.min(pageCount - 1, cursor))
  const start = pageIndex * 20
  return { pageCount, pageIndex, start, total, items: list.slice(start, start + 20) }
}
function summary(items, cursor) {
  const { pageCount, pageIndex, total, start, items: visible } = section(items, cursor)
  const rows = visible.map(item => Object.assign({}, item, {
    displayDue: stamp(item.dueAt), displayMastery: percent(item.mastery),
    href: url('study', {
      scopeId: item.scopeId, pointId: item.pointId, scopeType: item.scopeKind === 'COURSE' ? 'course' : 'path',
    }),
  }))
  return { pageCount, pageIndex, start, total, rows, overdue: items.filter(item => item.overdue).length }
}
function paths(items) {
  const list = []
  let next
  for (const path of items) {
    let learned = 0
    let total = 0
    for (const section of path.modules) {
      for (const point of section.points) {
        if (!point.active) continue
        total++
        if (point.mastered) learned++
        if (!point.mastered && (!next || (point.mastery || 0) < next.score)) {
          next = {
            score: point.mastery || 0, name: point.name, path: path.topic, module: section.title,
            href: url('study', { scopeId: path.id, pointId: point.id, scopeType: 'path' }),
          }
        }
      }
    }
    list.push({
      id: path.id, topic: path.topic, total, learned, ratio: total ? Math.round(100 * learned / total) : 0,
      href: url('study', { scopeId: path.id, scopeType: 'path' }),
    })
  }
  return { paths: list, next: next || null }
}
function tomorrow(now) {
  return new Date(now + (24 + 8) * 3600000).toISOString().slice(0, 10)
}
module.exports = { summary, paths, tomorrow, section }
