import test from 'node:test'
import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { page } from './native-helper.mjs'

const read = path => readFileSync(new URL('../../miniprogram/' + path, import.meta.url), 'utf8')
const manifest = JSON.parse(read('app.json'))
const appPages = new Set(manifest.pages)
const names = ['home', 'reviews', 'account', 'login', 'scan']

test('native project has a single app root, protected defaults and registered learning destinations', () => {
  const project = JSON.parse(read('project.config.json'))
  assert.equal(project.miniprogramRoot, './')
  assert.equal(project.appid, 'touristappid')
  assert.equal(project.setting.urlCheck, true)
  assert.equal(appPages.size, manifest.pages.length)
  assert.deepEqual(manifest.tabBar.list.map(item => item.pagePath), ['pages/home/index', 'pages/reviews/index', 'pages/account/index'])
  assert.deepEqual(JSON.parse(read(manifest.sitemapLocation)).rules, [{ action: 'disallow', page: '*' }])
  for (const name of names.concat(['study', 'course', 'assignments', 'attempt', 'chat', 'mistakes', 'similar'])) {
    assert.ok(appPages.has('pages/' + name + '/index'), 'Missing route ' + name)
  }
  for (const action of page('home').data.actions) assert.ok(appPages.has(action.href.split('?')[0].slice(1)))
})

test('native account, review and home WXML buttons, assets and static navigators have real targets', () => {
  for (const name of names) {
    const path = 'pages/' + name + '/index'
    const state = page(name)
    assert.ok(JSON.parse(read(path + '.json')).navigationBarTitleText)
    assert.ok(read(path + '.wxss').trim())
    const view = read(path + '.wxml')
    for (const [, handler] of view.matchAll(/\b(?:bind|catch):?[a-z]+="([^"]+)"/g)) {
      assert.equal(typeof state[handler], 'function', path + ' missing ' + handler)
    }
    for (const [, target] of view.matchAll(/\burl="(\/pages\/[^"]+)"/g)) {
      assert.ok(appPages.has(target.split('?')[0].slice(1)), path + ' points outside the app')
    }
    for (const [, src] of view.matchAll(/<image[^>]+src="(\/assets\/[^"]+)"/g)) assert.ok(read(src.slice(1)))
    const tags = []
    const contents = view.replace(/\{\{.*?\}\}/gs, '')
    for (const [tag, closing, type] of contents.matchAll(/<(\/?)([a-z][a-z-]*)\b[^>]*>/g)) {
      if (closing) assert.equal(tags.pop(), type, path + ' mismatched closing element')
      else if (!tag.endsWith('/>')) tags.push(type)
    }
    assert.deepEqual(tags, [], path + ' unclosed elements')
  }
})
