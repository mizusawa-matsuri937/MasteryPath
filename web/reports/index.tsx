import { useEffect, useState } from 'react'
import { ArrowLeft, ArrowRight, BookOpen, ChartNoAxesCombined, RefreshCw } from 'lucide-react'
import { errorText, request } from '../src/api'
import { Loading, Problem } from '../src/components/ui'
import { courseHref } from '../src/courses/model'
import { useAccount } from '../src/identity/session'
import type { Route } from '../src/routes'
import { isPersonal, isTeaching, periodError, recent, reportHref, type Directory, type Period } from './data'
import { PeriodPicker } from './PeriodPicker'
import { ReportPanel } from './ReportPanel'
import './reports.css'

export function ReportsPage({ route }: { route: Route }) {
  const { me } = useAccount()
  return <section className="content reports">
    {me.account
      ? <Access key={JSON.stringify([me.learnerId, me.account.id, route.hash])} route={route} />
      : <><h1>学习报告</h1><p>登录后可查看自己的学习统计。</p>
        <a className="btn primary" href="#/account/login">登录账号</a></>}
  </section>
}

function Access({ route }: { route: Route }) {
  const [directory, setDirectory] = useState<Directory>()
  const [failure, setFailure] = useState('')
  const [revision, setRevision] = useState(0)
  function retry() {
    setFailure('')
    setDirectory(undefined)
    setRevision(value => value + 1)
  }

  useEffect(() => {
    let current: AbortController | undefined
    let stopped = false
    function reject(message: string) {
      stopped = true
      current?.abort()
      setDirectory(undefined)
      setFailure(message)
    }
    // A PDF or an advice request can be the first to discover revocation.
    function revoked(event: Event) {
      const { path, code, status } = (event as CustomEvent).detail
      if (path.startsWith('/reports/') && (status === 401 || status === 403 || code === 'SESSION_CHANGED')) {
        reject('当前账号无权查看这份报告，请重新确认身份和学习范围。')
      }
    }
    async function refresh() {
      if (stopped || document.hidden) return
      current?.abort()
      current = new AbortController()
      const { signal } = current
      try {
        const list = await request<Directory>('/reports/scopes', { signal })
        if (!signal.aborted) setDirectory(list)
      } catch (reason) {
        if (!signal.aborted) reject(errorText(reason))
      }
    }
    void refresh()
    const interval = window.setInterval(refresh, 15_000)
    window.addEventListener('focus', refresh)
    window.addEventListener('mp:access', revoked)
    document.addEventListener('visibilitychange', refresh)
    return () => {
      stopped = true
      current?.abort()
      window.clearInterval(interval)
      window.removeEventListener('focus', refresh)
      window.removeEventListener('mp:access', revoked)
      document.removeEventListener('visibilitychange', refresh)
    }
  }, [revision])

  if (failure) return <><h1>学习报告</h1><Problem message={failure} retry={retry} /></>
  if (!directory) return <Loading>正在核对可查看的报告…</Loading>
  return <Workspace directory={directory} route={route} retry={retry} />
}

function Workspace({ directory, route, retry }: { directory: Directory; route: Route; retry: () => void }) {
  const { today, items } = directory
  const teaching = !!route.id
  const options = items.filter(teaching ? isTeaching : isPersonal)
  const teachers = items.filter(isTeaching)
  const [selected] = useState(() => route.id || (route.query.get('scopeId') ?? options[0]?.id))
  const scope = options.find(item => item.id === selected)
  const [period, setPeriod] = useState<Period>(() => {
    const { query } = route
    if (query.has('start') || query.has('end')) return {
      start: query.get('start') || '', end: query.get('end') || '',
    }
    return recent(today, 30)
  })
  const [revision, setRevision] = useState(0)
  function show(next: Period) {
    setPeriod(next)
    setRevision(value => value + 1)
  }
  const invalid = periodError(period, today)
  if ((!scope && selected !== undefined) || route.section || route.item) {
    return <>
      <h1>{teaching ? '班级报告' : '个人报告'}</h1>
      <Problem message={teaching ? '无权查看该班级报告。仅本班任课教师可以查看。' : '无权查看这个学习范围的个人报告。'} retry={retry} />
      <a className="link rpt-back" href={teaching ? '#/courses' : '#/reports'}><ArrowLeft />{teaching ? '返回我的课程' : '返回个人报告'}</a>
    </>
  }
  return <>
    {teaching && scope && <a className="link rpt-back" href={courseHref(scope.id)}><ArrowLeft />返回课程</a>}
    <header className="page-heading rpt-heading">
      <div><h1>{teaching ? '班级报告' : '个人报告'}</h1>
        <p>{teaching ? '查看本班知识点掌握情况、常见错因和提问主题。' : '回顾掌握度、复习进度和已确认的错因。'}</p>
      </div>
      {teaching ? <a className="link" href="#/reports">个人报告<ArrowRight /></a>
        : teachers.length > 0 && <a className="btn" href={reportHref(teachers[0], recent(today, 30))}>
          <ChartNoAxesCombined />班级报告<ArrowRight /></a>}
    </header>
    {!scope ? <div className="rpt-state">
      <span className="symbol"><BookOpen /></span>
      <h2>暂无可选的学习范围</h2>
      <p>创建学习路径或以学生身份加入课程后，即可在这里查看个人报告。</p>
      <a className="link" href="#/">前往学习空间<ArrowRight /></a>
    </div> : <>
      <div className="rpt-filters">
        <label className="field">
          <span>{teaching ? '授课班级' : '学习范围'}</span>
          <select className="input" value={scope.id} onChange={event => {
            const target = options.find(item => item.id === event.target.value)
            if (target) location.hash = reportHref(target, invalid ? recent(today, 30) : period)
          }}>
            {options.map(item => <option key={item.id} value={item.id}>
              {teaching ? '' : item.kind === 'PATH' ? '路径 · ' : '课程 · '}{item.name}
            </option>)}
          </select>
        </label>
        <PeriodPicker today={today} value={period} apply={show} />
      </div>
      {invalid ? <Problem message={invalid} /> : <>
        <div className="rpt-current">
          <h2>{scope.name}</h2>
          <span>{period.start} 至 {period.end} · 北京时间</span>
          <button type="button" className="link" onClick={() => show(period)}><RefreshCw />刷新报告</button>
        </div>
        <ReportPanel key={JSON.stringify([scope.id, period, revision])}
          scope={scope} query={{ scopeId: scope.id, ...period }} />
      </>}
    </>}
  </>
}
