const api = require('../../common/api')
const plan = require('../../common/plan')

const blank = { paths: [], next: null, due: null, overdue: 0, pathError: '', reviewError: '' }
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
  async refresh() {
    if (!api.requireLogin()) return
    const actor = api.learnerId()
    const view = this.view = {}
    const live = () => view === this.view && actor === api.learnerId()
    this.setData({ loading: true, reviewError: '', pathError: '' })
    await Promise.all([
      api.request('/reviews').then(({ items }) => {
        if (!live()) return
        const { overdue } = plan.summary(items)
        api.updateBadge(items)
        this.setData({ due: items.length, overdue })
      }).catch(error => {
        if (live()) {
          this.setData({ due: null, overdue: 0, reviewError: api.errorText(error) })
          api.updateBadge([])
        }
      }),
      api.request('/paths').then(({ items }) => {
        if (live()) this.setData(plan.paths(items))
      }).catch(error => {
        if (live()) this.setData({ paths: [], next: null, pathError: api.errorText(error) })
      }),
    ])
    if (live()) this.setData({ loading: false })
  },
})
