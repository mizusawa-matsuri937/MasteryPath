import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { native, fixture, input, tap } from './study-harness.mjs'

const read = name => readFileSync(new URL('../../miniprogram/' + name, import.meta.url), 'utf8')
const shared = read('components/study-kit/state.wxml')
const fragments = new Map([...shared.matchAll(/<template name="([^"]+)">([\s\S]*?)<\/template>/g)].map(m => [m[1], m[2]]))
for (const name of ['study', 'course', 'assignments', 'attempt', 'mistakes', 'similar', 'chat']) {
  test('native view bindings and local stylesheet: ' + name, () => {
    const { page } = native(name)
    const path = 'pages/' + name + '/index'
    const wxml = read(path + '.wxml')
    const templates = [...wxml.matchAll(/<template is="([^"]+)"/g)].map(m => {
      assert.ok(fragments.has(m[1]), 'missing template ' + m[1])
      return fragments.get(m[1])
    })
    for (const xml of [wxml, ...templates]) {
      for (const [, method] of xml.matchAll(/(?:bind|catch):?\w+="([^"]+)"/g)) {
        assert.equal(typeof page[method], 'function', 'missing method ' + method)
      }
    }
    assert.match(read(path + '.wxss'), /@import "\.\.\/\.\.\/components\/study-kit\/style\.wxss"/)
    assert.ok(JSON.parse(read(path + '.json')).navigationBarTitleText)
  })
}

const { course } = fixture('web')
const points = Array.from({ length: 5000 }, (_, i) => ({
  active: true, id: 'p' + i, name: '操作系统知识点'.repeat(10) + i, type: '概念', mastery: 0,
}))
const catalog = { chapters: [{ title: '章'.repeat(120), sections: [{ title: '节'.repeat(120), points }] }] }
test('the five thousand point server limit fits the native view bridge, with stable pagination', async () => {
  const { page } = native('study', { query: { scopeType: 'course', scopeId: course.id },
    handle: (_, path) => path.endsWith('/catalog') ? catalog : course })
  await page.onShow()
  assert.equal(page.data.points.length, 40)
  assert.equal(page.data.pages.points.total, 125)
  assert.ok(Buffer.byteLength(JSON.stringify(page.data)) < 1000000)
  page.turnPage(tap({ field: 'points', step: 1 }))
  assert.equal(page.data.points[0].id, 'p40')
  page.onHide()
  assert.equal(Object.keys(page.collections).length, 0)
})
test('the last catalog group is selectable and preserves the exact point ID', async () => {
  const { page } = native('mistakes', { query: { courseId: course.id, mode: 'new' },
    handle: (_, path) => path.endsWith('/catalog') ? catalog : { items: [course] } })
  await page.onShow()
  assert.equal(page.data.groups.length, 100)
  page.chooseGroup(input(99))
  page.point(input(50))
  assert.equal(page.data.form.pointId, 'p4999')
  assert.equal(page.data.filterPoint, 50)
  assert.ok(Buffer.byteLength(JSON.stringify(page.data)) < 1000000)
})
