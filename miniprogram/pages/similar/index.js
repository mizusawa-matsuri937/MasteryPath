const { api, key, studyPage, problem, RELOAD } = require('../../components/study-kit/page')
const { preview } = require('../../components/study-kit/learning')

studyPage({
  data: {
    topic: '', round: 0, restricted: false, canPractice: false,
    items: [], earlier: [], notice: '', count: 1, counts: [1, 2, 3],
  },
  async read() {
    const id = key(this.args.mistakeId)
    const value = await api.request('/mistakes/' + id)
    if (value.mistakeId !== id) throw problem('错题记录不匹配，请重新进入。')
    const latest = this.draft.latest || []
    const items = []
    const earlier = []
    for (const { card, feedback } of value.attempts) {
      if (card.mistakeId !== id) continue
      const entry = preview(card, feedback)
      if (latest.includes(entry.id)) items.push(entry)
      else earlier.push(entry)
    }
    items.sort((a, b) => latest.indexOf(a.id) - latest.indexOf(b.id))
    return {
      topic: value.pointName, round: value.round, canPractice: value.canPractice, restricted: value.restricted,
      count: this.draft.count || 1, items, earlier, notice: this.draft.notice || '',
    }
  },
  choose(e) {
    this.draft.count = Number(e.currentTarget.dataset.count)
    this.setData({ count: this.draft.count })
  },
  start() {
    const { count, canPractice } = this.data
    if (!canPractice || ![1, 2, 3].includes(count)) return
    return this.act('正在准备题卡', async live => {
      const id = key(this.args.mistakeId)
      const batch = await api.send('/mistakes/' + id + '/similar', { count })
      if (!live()) return
      if (batch.items.length > count || batch.items.some(c => c.mistakeId !== id || c.source !== 'SIMILAR')) {
        throw problem('练习来源与错题不一致。请返回错题本重新核对。')
      }
      this.draft.latest = batch.items.map(c => key(c.attemptId))
      this.draft.notice = batch.notice || (batch.items.length ? '' : '暂无可用题卡，建议先回看资料。')
      return RELOAD
    })
  },
})
