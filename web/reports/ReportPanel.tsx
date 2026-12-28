import { useLayoutEffect, useRef, useState } from 'react'
import { CircleHelp, Download, FileChartColumn, ShieldCheck, Sparkles } from 'lucide-react'
import { Loading, Problem } from '../src/components/ui'
import { useAction, useResource } from '../src/components/hooks'
import { ClassroomCharts, PersonalCharts } from './charts'
import {
  getAdvice, isTeaching, queryString, reportPath, savePdf,
  type Advice, type Query, type Report, type Scope,
} from './data'

type Props = { scope: Scope; query: Query }

export function ReportPanel({ scope, query }: Props) {
  const { value, error, loading, reload } = useResource<Report>(reportPath(scope) + queryString(query))
  if (loading) return <Loading>正在读取统计结果…</Loading>
  if (error) return <Problem message={error} retry={reload} />
  const teaching = isTeaching(scope)
  if (!value || value.scope?.id !== scope.id || value.scope.kind !== scope.kind
    || value.scope.role !== scope.role || value.start !== query.start || value.end !== query.end
    || teaching !== ('hidden' in value)) {
    return <Problem message="返回的报告与当前范围或日期不一致，请重新读取。" retry={reload} />
  }
  const ready = value.status === 'READY'
  return <div className="rpt-result">
    {value.status === 'HIDDEN' ? <div className="rpt-state">
      <span className="symbol"><ShieldCheck /></span>
      <h2>统计项已隐藏</h2>
      <p>为保护学生隐私，同一细项至少需要 5 名不同学生。合并后仍不足或可能由差额反推的结果不会显示。</p>
    </div> : value.status === 'EMPTY' ? <div className="rpt-state">
      <span className="symbol"><FileChartColumn /></span><h2>暂无数据</h2>
      <p>所选期间没有可统计的学习记录。可以调整日期或切换{teaching ? '授课班级' : '学习范围'}。</p>
    </div> : 'hidden' in value ? <ClassroomCharts data={value} /> : <PersonalCharts data={value} />}
    <div className="rpt-actions">
      <AdvicePanel scope={scope} query={query} ready={ready} />
      {!teaching && <Export query={query} />}
    </div>
    <Method teaching={teaching} />
  </div>
}

// Scope/date changes unmount both actions. Abort the request as well as
// discarding its response so a delayed export cannot download another report.
function useReportAction() {
  const controller = useRef<AbortController | undefined>(undefined)
  const action = useAction()
  useLayoutEffect(() => () => controller.current?.abort(), [])
  function run(task: (signal: AbortSignal) => Promise<void>) {
    void action.run(async () => {
      controller.current = new AbortController()
      await task(controller.current.signal)
    })
  }
  return { run, error: action.error, busy: action.busy }
}

function Export({ query }: { query: Query }) {
  const { busy, error, run } = useReportAction()
  const [started, setStarted] = useState(false)
  return <div className="rpt-export">
    <button type="button" className="btn" disabled={busy} onClick={() => run(async signal => {
      setStarted(false)
      await savePdf(query, signal)
      if (!signal.aborted) setStarted(true)
    })}><Download />{busy ? '正在导出…' : '导出 PDF'}</button>
    {started && <small role="status">已开始下载</small>}
    <Problem message={error} />
  </div>
}

function AdvicePanel({ scope, query, ready }: Props & { ready: boolean }) {
  const { busy, error, run } = useReportAction()
  const [advice, setAdvice] = useState<Advice>()
  const label = isTeaching(scope) ? '教学建议' : '学习建议'
  return <div className="rpt-advice">
    <h2><Sparkles />{label}</h2>
    {ready && <p className="rpt-hint">按需生成，仅使用本报告可见的统计结果。</p>}
    {!ready && <p className="rpt-hint">有可展示的统计结果后才能生成建议。</p>}
    <div aria-live="polite">
      {advice?.status === 'READY' && advice.text
        ? <p className="rpt-advice-text">{advice.text}</p>
        : advice && <p className="rpt-advice-text">{advice.status === 'EMPTY'
          ? '暂无可用于生成建议的统计数据。' : '建议服务暂不可用，仍可查看完整统计结果。'}</p>}
    </div>
    <Problem message={error} />
    <button type="button" className="btn compact" disabled={!ready || busy}
      onClick={() => run(async signal => {
        setAdvice(undefined)
        const response = await getAdvice(scope, query, signal)
        if (!signal.aborted) setAdvice(response)
      })}>
      {busy ? '正在生成…' : advice?.status === 'READY' ? '重新生成' : '生成' + label}
    </button>
  </div>
}

function Method({ teaching }: { teaching: boolean }) {
  return <details className="rpt-method">
    <summary><CircleHelp />统计口径</summary>
    {teaching ? <ul>
      <li>每名学生在每个知识点只计一次，取截至期末最近的有效判分。缺测不计入均值，有效零分计入。</li>
      <li>错因按确认时间和期末前的更正记录统计，提问主题按提问时间归集。两者均按不同学生人数排序。</li>
      <li>每项至少 5 名学生。可比细项合并后按人去重，合并后仍不足或能通过合计、差额反推的细项会隐藏。</li>
    </ul> : <ul>
      <li>掌握度取截至期末最近一次有效判分的快照，掌握状态沿用当时的阈值。</li>
      <li>连续学习从期末向前逐日回看，每天至少一次有效作答。遇到中断即停止，天数可能超过所选期间。</li>
      <li>复习完成率按轮次计算。期内首次实际到期的轮次中，截至期末已完成的占比即为完成率。答错也算完成，没有到期轮次时不显示比率。</li>
      <li>错因按期内确认的错题统计，类别取期末前最后一次更正的结果。</li>
    </ul>}
  </details>
}
