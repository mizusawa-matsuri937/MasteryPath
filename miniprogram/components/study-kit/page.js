// Never put drafts or authorization-bearing resources into persistent local storage.
const RELOAD = Object.freeze({})
const api = require('../../common/api')

function problem(message) { return Object.assign(new Error(message), { code: 'INVALID_VIEW' }) }

function key(value) {
  if (!/^[a-zA-Z0-9_-]{1,128}$/.test(value || '')) throw problem('链接无效，请重新进入。')
  return value
}

function denied(error) {
  return [401, 403].includes(error.status) ||
    ['SESSION_CHANGED', 'ACCOUNT_DISABLED', 'ACCESS_DENIED', 'ANSWER_RESTRICTED'].includes(error.code)
}

function go(name, params, replace) {
  const url = api.url(name, params || {})
  const deep = typeof getCurrentPages === 'function' && getCurrentPages().length >= 9
  const navigate = replace || deep ? wx.redirectTo : wx.navigateTo
  navigate({ url, fail: () => wx.showToast({ title: '无法打开，请返回后再试。', icon: 'none' }) })
}

function modal(title, content, confirmText) {
  return new Promise(resolve => wx.showModal({
    title, content, confirmText, confirmColor: '#086950',
    success: result => resolve(result.confirm), fail: () => resolve(false),
  }))
}

// Subdivide large catalogs and histories before they cross the native setData bridge.
function pageSlice(page, field, cursor) {
  const { data, size } = page.collections[field]
  const total = Math.ceil(data.length / size)
  const current = Math.max(1, Math.min(total, cursor || 1))
  page.cursors[field] = current
  const rows = data.slice((current - 1) * size, current * size)
  return { rows, pager: { field, current, total } }
}

// Every foreground entry revalidates access. Leaving invalidates requests already in flight.
function studyPage(spec) {
  const empty = Object.assign({ pages: {}, loading: true, busy: '', error: '', blocked: false }, spec.data)
  const clear = page => {
    page.generation++
    page.visible = false
    page.collections = {}
    clearTimeout(page.timer)
    page.setData(empty)
  }
  Page(Object.assign({}, spec, {
    data: empty,
    onLoad(query) {
      this.args = Object.assign({}, query)
      this.draft = {}
      this.cursors = {}
      this.generation = 0
      this.owner = api.learnerId()
    },
    onShow() {
      if (!api.requireLogin()) return
      if (!this.owner || this.owner !== api.learnerId()) {
        this.draft = {}
        this.pending = null
        clear(this)
        wx.switchTab({ url: '/pages/home/index' })
        return
      }
      this.visible = true
      return this.refresh()
    },
    onHide() { clear(this) },
    onUnload() {
      this.generation++
      this.visible = false
      this.collections = {}
      this.draft = {}
      this.pending = null
      this.owner = ''
      clearTimeout(this.timer)
    },
    live(id) {
      return this.visible && id === this.generation && this.owner === api.learnerId()
    },
    async refresh() {
      if (!this.live(this.generation) || this.data.busy) return
      const id = ++this.generation
      clearTimeout(this.timer)
      this.collections = {}
      this.setData(empty)
      try {
        const value = await this.read(() => this.live(id))
        if (!this.live(id)) return
        const pages = {}
        for (const field of Object.keys(spec.batch || {})) {
          if (!Array.isArray(value[field])) continue
          this.collections[field] = { data: value[field], size: spec.batch[field] }
          const { rows, pager } = pageSlice(this, field, this.cursors[field])
          value[field] = rows
          pages[field] = pager
        }
        this.setData(Object.assign({ loading: false, pages }, value))
        if (this.afterRead) this.afterRead()
        if (this.pending) {
          const pending = this.pending
          this.pending = null
          pending()
        }
      } catch (error) {
        if (this.live(id)) this.failed(error, true)
      }
    },
    turnPage(event) {
      if (!this.live(this.generation) || this.data.busy || this.data.blocked) return
      const { field, step } = event.currentTarget.dataset
      if (!this.collections[field]) return
      const { rows, pager } = pageSlice(this, field, this.cursors[field] + Number(step))
      this.setData({ [field]: rows, pages: { ...this.data.pages, [field]: pager } })
      wx.pageScrollTo({ scrollTop: 0, duration: 150 })
    },
    failed(error, initial) {
      if (denied(error)) {
        this.collections = {}
        this.draft = {}
        this.pending = null
        clearTimeout(this.timer)
        this.generation++
        this.setData(Object.assign({}, empty, { blocked: true, loading: false, error: api.errorText(error) }))
      } else {
        this.setData({ error: api.errorText(error), loading: false, blocked: !!initial })
      }
    },
    async act(label, operation) {
      const id = this.generation
      if (!this.live(id) || this.data.loading || this.data.busy || this.data.blocked) return
      this.setData({ busy: label, error: '' })
      try {
        const updates = await operation(() => this.live(id))
        if (this.live(id) && updates === RELOAD) {
          this.setData({ busy: '' })
          return this.refresh()
        }
        if (this.live(id) && updates) this.setData(updates)
      } catch (error) {
        if (this.live(id)) this.failed(error, false)
      } finally {
        if (this.live(id)) this.setData({ busy: '' })
      }
    },
    // Camera and scanner may temporarily background the page. Apply their result only
    // after the originating user has returned and the resource has passed a fresh read.
    afterPicker(action) {
      if (!this.owner || this.owner !== api.learnerId()) return
      if (!this.visible || this.data.loading) this.pending = action
      else if (!this.data.blocked) action()
    },
    home() { wx.switchTab({ url: '/pages/home/index' }) },
    reviews() { wx.switchTab({ url: '/pages/reviews/index' }) },
    courses() { go('course') },
    openAttempt(event) { go('attempt', { attemptId: event.currentTarget.dataset.id }) },
  }))
}

module.exports = { RELOAD, api, problem, go, key, studyPage, modal, denied }
