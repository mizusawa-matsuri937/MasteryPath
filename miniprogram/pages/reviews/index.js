const api = require('../../common/api')
const plan = require('../../common/plan')
const platform = require('../../common/platform')

const blank = { rows: [], pageCount: 1, pageIndex: 0, total: 0, start: 0, overdue: 0, editing: '', date: '', time: '', active: '', error: '', feedback: '', notice: '' }

Page({
  data: Object.assign({ loading: true, busy: false }, blank),
  onShow() {
    if (!api.requireLogin('reviews')) return
    return this.refresh()
  },
  onHide() {
    this.view = null
    this.setData(Object.assign({ loading: true, busy: false }, blank))
  },
  onUnload() { this.view = null },
  async onPullDownRefresh() {
    try { await this.refresh() } finally { wx.stopPullDownRefresh() }
  },
  async refresh() {
    if (this.data.busy || !api.requireLogin('reviews')) return
    const actor = api.learnerId()
    const view = this.view = {}
    this.setData({ loading: true, error: '', feedback: '', notice: '', editing: '', active: '' })
    try {
      const result = await api.request('/reviews')
      if (this.view !== view || api.learnerId() !== actor) return
      view.items = result.items
      this.setData(plan.summary(result.items, this.data.pageIndex))
      api.updateBadge(result.items)
    } catch (error) {
      if (this.view !== view || api.learnerId() !== actor) return
      this.setData(Object.assign({}, blank, { error: api.errorText(error) }))
      api.updateBadge([])
    } finally {
      if (this.view === view) this.setData({ loading: false })
    }
  },
  turn(event) {
    if (!this.view || !this.view.items || this.data.loading || this.data.busy) return
    this.cancel()
    this.setData(plan.summary(this.view.items, this.data.pageIndex + Number(event.currentTarget.dataset.step)))
    wx.pageScrollTo({ scrollTop: 0, duration: 180 })
  },
  find(event) {
    const id = event.currentTarget.dataset.id
    return this.data.rows.find(item => item.roundId === id)
  },
  edit(event) {
    if (this.data.busy || this.data.loading) return
    const row = this.find(event)
    if (row) this.setData({
      editing: row.roundId, date: plan.tomorrow(Date.now()), time: '19:00',
      active: '', feedback: '', notice: '',
    })
  },
  date(event) { this.setData({ date: event.detail.value }) },
  time(event) { this.setData({ time: event.detail.value }) },
  cancel() { this.setData({ editing: '', feedback: '', active: '' }) },
  async act(event, action) {
    if (this.data.loading || this.data.busy || !api.requireLogin('reviews')) return
    const row = this.find(event)
    if (!row) return
    const view = this.view
    const actor = api.learnerId()
    const live = () => view === this.view && actor === api.learnerId()
    this.setData({ active: row.roundId, busy: true, feedback: '', notice: '' })
    try {
      const path = '/reviews/' + encodeURIComponent(row.roundId)
      await action(path, row, live)
    } catch (error) {
      if (!live()) return
      if ([401, 403].includes(error.status)) {
        view.items = null
        this.setData(Object.assign({}, blank, { error: '任务不可访问，请刷新复习清单。' }))
        api.updateBadge([])
      } else this.setData({ feedback: api.errorText(error) })
    } finally {
      if (live()) this.setData({ busy: false })
    }
  },
  reschedule(event) {
    const { editing, date, time } = this.data
    if (!editing || editing !== event.currentTarget.dataset.id || !date || !time) return
    return this.act(event, async (path, row, live) => {
      const dueAt = date + 'T' + time + ':00+08:00'
      const saved = await api.send(path + '/reschedule', { dueAt })
      if (!live()) return
      if (saved.roundId !== row.roundId || Date.parse(saved.dueAt) !== Date.parse(dueAt)) {
        throw platform.problem('未能核对新的复习时间，请刷新确认。')
      }
      this.setData({ busy: false })
      const actor = api.learnerId()
      const reading = this.refresh()
      const refreshedView = this.view
      await reading
      if (!this.data.error && actor === api.learnerId() && this.view === refreshedView) {
        this.setData({ notice: row.pointName + ' 已改至 ' + api.stamp(saved.dueAt) + '（北京）' })
      }
    })
  },
  practice(event) {
    return this.act(event, async (path, row, live) => {
      const card = await api.send(path + '/practice')
      if (!live()) return
      if (!card.attemptId || card.scopeId !== row.scopeId || card.pointId !== row.pointId || card.source !== 'REVIEW') {
        throw platform.problem('题卡与复习任务不符，请刷新后重试。')
      }
      await new Promise((resolve, reject) => {
        wx.navigateTo({ url: api.url('attempt', { attemptId: card.attemptId }), success: resolve,
          fail: () => reject(platform.problem('题卡未打开，可在作答历史中重新进入。')) })
      })
    })
  },
})
