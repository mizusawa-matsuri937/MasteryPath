const api = require('../../common/api')
const plan = require('../../common/plan')

const blank = { paths: [], pageCount: 1, pageIndex: 0, next: null, due: null, overdue: 0, pathError: '', reviewError: '' }
Page({
  data: Object.assign({}, blank, {
    name: '', loading: true, studyUrl: api.url('study'), reviewUrl: api.url('reviews'),
    actions: [
      { page: 'course', label: '我的课程', href: api.url('course') },
      { page: 'assignments', label: '课程作业', href: api.url('assignments') },
      { page: 'mistakes', label: '错题本', href: api.url('mistakes') },
      { page: 'study', label: '作答历史', href: api.url('study', { history: 1 }) },
    ],
  }),
  onShow() {
    if (!api.requireLogin()) return
    this.setData({ name: api.account().displayName })
    return this.refresh()
  },
  onHide() {
    this.view = null
    this.setData(Object.assign({ name: '', loading: true }, blank))
  },
  onUnload() { this.view = null },
  async onPullDownRefresh() {
    try { await this.refresh() } finally { wx.stopPullDownRefresh() }
  },
  turn(event) {
    if (!this.view || !this.view.paths || this.data.loading) return
    const shown = plan.section(this.view.paths, this.data.pageIndex + Number(event.currentTarget.dataset.step))
    this.setData({ paths: shown.items, pageIndex: shown.pageIndex })
    wx.pageScrollTo({ selector: '.path-title', duration: 180 })
  },
  async refresh() {
    if (!api.requireLogin()) return
    const actor = api.learnerId()
    const view = this.view = {}
    const live = () => view === this.view && actor === api.learnerId()
    this.setData({ loading: true, reviewError: '', pathError: '' })
    await Promise.all([
      api.request('/reviews').then(({ items }) => {
        if (!live()) return
        const overdue = items.filter(item => item.overdue).length
        api.updateBadge(items)
        this.setData({ due: items.length, overdue })
      }).catch(error => {
        if (live()) {
          this.setData({ due: null, overdue: 0, reviewError: api.errorText(error) })
          api.updateBadge([])
        }
      }),
      api.request('/paths').then(({ items }) => {
        if (!live()) return
        const { paths, next } = plan.paths(items)
        view.paths = paths
        const shown = plan.section(paths, this.data.pageIndex)
        this.setData({ paths: shown.items, next, pageCount: shown.pageCount, pageIndex: shown.pageIndex })
      }).catch(error => {
        if (live()) this.setData({ paths: [], pageIndex: 0, pageCount: 1, next: null, pathError: api.errorText(error) })
      }),
    ])
    if (live()) this.setData({ loading: false })
  },
})
