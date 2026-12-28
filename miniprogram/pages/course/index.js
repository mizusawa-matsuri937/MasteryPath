const { api, go, key, studyPage, RELOAD } = require('../../components/study-kit/page')
const { courses, invitation } = require('../../components/study-kit/learning')

studyPage({
  batch: { list: 30 },
  data: { list: [], code: '', preview: null, joined: '' },

  async read() {
    const list = await courses()
    return { list, code: this.draft.code || invitation(this.args.code), joined: this.draft.joined || '' }
  },
  chooseClass(e) {
    go('study', { scopeId: e.currentTarget.dataset.id, scopeType: 'course' })
  },
  input(e) {
    this.draft.code = e.detail.value.trim()
    this.setData({ code: this.draft.code, preview: null, error: '' })
  },
  scan() {
    wx.scanCode({
      scanType: ['qrCode'],
      success: result => this.afterPicker(() => {
        const code = invitation(result.result)
        this.draft.code = code
        this.setData({ code, preview: null, error: code ? '' : '未识别到课程邀请码，请手动输入 6 位数字。' })
        if (code) this.inspect()
      }),
      fail: () => this.afterPicker(() => this.setData({ error: '未完成扫码，仍可手动输入邀请码。' })),
    })
  },
  inspect() {
    const code = this.data.code
    if (!/^\d{6}$/.test(code)) return this.setData({ error: '请输入 6 位数字邀请码。' })
    return this.act('核对中', async () => ({ preview: await api.send('/courses/preview', { code }) }))
  },
  cancel() { this.setData({ preview: null, error: '' }) },
  join() {
    const { code, preview } = this.data
    if (!preview) return
    return this.act('加入中', async live => {
      const item = await api.send('/courses/join', { code, courseId: key(preview.id) })
      if (!live()) return
      this.draft = { joined: item.name }
      this.args = {}
      return RELOAD
    })
  },
})
