import { CalendarCheck2, CircleCheck, Flame, ListChecks, ShieldCheck } from 'lucide-react'
import { useState, type ReactNode } from 'react'
import type { Classroom, Count, Personal, Point } from './data'

const fraction = new Intl.NumberFormat('zh-CN', { style: 'percent', maximumFractionDigits: 2 })
const percent = (value: number) => fraction.format(value)

export function PersonalCharts({ data }: { data: Personal }) {
  const { due, completed, rate } = data.reviews
  return <>
    <dl className="rpt-metrics">
      <div><dt><ListChecks />有效作答</dt><dd>{data.gradedCount}<span>次</span></dd>
        <small>统计期间内的有效判分</small></div>
      <div><dt><Flame />连续学习</dt><dd>{data.streakDays}<span>天</span></dd>
        <small>从期末向前连续回溯</small></div>
      <div><dt><CalendarCheck2 />复习完成率</dt>
        {due > 0 && rate !== null ? <>
          <dd>{percent(rate)}</dd><small>已完成 {completed} 轮，共到期 {due} 轮</small>
        </> : <><dd className="rpt-no-rate">暂无到期</dd><small>本期没有到期的复习轮次</small></>}
      </div>
    </dl>
    <div className="rpt-charts">
      <Points rows={data.points} />
      <Counts title="错因分布" rows={data.causes} unit="题" empty="本期暂无已确认的错题" />
    </div>
  </>
}

export function ClassroomCharts({ data }: { data: Classroom }) {
  // Never compute a cohort total or a residual category from released rows.
  const minimum = Math.max(5, data.minimum)
  const causes = data.causes.filter(item => item.count >= minimum)
  const topics = data.topics.filter(item => item.count >= minimum)
  return <>
    <p className="rpt-privacy"><ShieldCheck />仅展示至少 {minimum} 名学生参与且无法反推小样本的统计项。</p>
    <Points rows={data.points} teaching hidden={data.hidden.points} />
    <div className="rpt-charts rpt-halves">
      <Counts title="高频错因" rows={causes} hidden={data.hidden.causes || causes.length !== data.causes.length}
        unit="人" empty="本期暂无已确认的错因" />
      <Counts title="提问主题" rows={topics} hidden={data.hidden.topics || topics.length !== data.topics.length}
        unit="人" empty="本期暂无提问记录" />
    </div>
  </>
}

function Chart<T>({ title, hint, rows, empty, hidden, render }: {
  title: string; hint: string; rows: T[]; empty: string; hidden?: boolean
  render: (item: T) => ReactNode
}) {
  const [expanded, setExpanded] = useState(false)
  return <section className="rpt-chart" aria-label={title}>
    <h2>{title}</h2>
    {!!rows.length && <>
      <p className="rpt-hint">{hint}</p>
      <ol>{(expanded ? rows : rows.slice(0, 6)).map(render)}</ol>
      {rows.length > 6 && <button type="button" className="link" aria-expanded={expanded}
        onClick={() => setExpanded(!expanded)}>{expanded ? '收起' : '展开全部' + title}</button>}
    </>}
    {hidden ? <p className="rpt-hidden"><ShieldCheck />{rows.length ? '部分细项已按样本保护规则隐藏' : '该项已按样本保护规则隐藏'}</p>
      : !rows.length && <p className="rpt-hint">{empty}</p>}
  </section>
}

function Points({ rows, teaching, hidden }: {
  rows: (Point & { mastered?: boolean })[]; teaching?: boolean; hidden?: boolean
}) {
  return <Chart title={teaching ? '知识点平均掌握度' : '期末掌握度'} hidden={hidden}
    hint={teaching ? '每人每点只计一次，缺测不计，有效零分计入' : '按掌握度从低到高，保留当时的判定结果'}
    rows={[...rows].sort((a, b) => a.mastery - b.mastery)}
    empty="截至期末暂无有效判分"
    render={point => <li key={point.pointId} className="rpt-point">
      <div className="rpt-point-line">
        <span>{point.name}</span>
        {!teaching && <small className={point.mastered ? 'rpt-mastered' : ''}>
          {point.mastered ? <><CircleCheck />已掌握</> : '学习中'}
        </small>}
        <strong>{percent(point.mastery)}</strong>
      </div>
      <div className="rpt-track" aria-hidden="true"><span style={{ width: percent(point.mastery) }} /></div>
    </li>} />
}

function Counts({ title, rows, unit, hidden, empty }: {
  title: string; rows: Count[]; unit: string; hidden?: boolean; empty: string
}) {
  return <Chart title={title} hidden={hidden} empty={empty}
    hint={unit === '人' ? '按不同学生人数排序' : '按期内确认的错题数排序'}
    rows={[...rows].sort((a, b) => b.count - a.count)}
    render={item => <li key={item.name} className="rpt-count">
      <span>{item.name}</span><strong>{item.count} {unit}</strong>
    </li>} />
}
