import { useEffect, useRef, useState, type FormEvent } from 'react'
import {
  ArrowDown, ArrowUp, BookOpen, BookOpenCheck, Boxes, CalendarClock, ChevronDown, ChevronRight, GitFork, MessageSquareText, Route,
  Layers, LibraryBig, Lightbulb, Link2, ListTree, Network, Pencil, Plus, Search, Shapes, WandSparkles, Waypoints,
} from 'lucide-react'
import { key, request, send } from '../api'
import { useAction } from '../components/hooks'
import { IconButton, Problem } from '../components/ui'
import { activePoints, libraryHref, recommendedPoint, studyHref, type Hit, type Path, type Point, type SearchResult } from '../model'
import { useWorkspace } from '../workspace'
import { SourceDialog, position } from '../library/Sources'
import { Editor, type EditMode } from './Editor'

import { fromProposal, type Draft, type Proposal } from './draft'
import { Reschedule } from '../study/Reviews'
import { formatTime, percentage } from '../study/types'
import { MapOverview } from './MapOverview'

const icons = { '概念': Lightbulb, '流程': GitFork, '记忆': BookOpen, '设计': Shapes }
export function PathPage({ path }: { path: Path }) {
  const [edit, setEdit] = useState<EditMode>()
  const [proposal, setProposal] = useState<Draft>()
  const generation = useAction()
  const generating = useRef<AbortController | null>(null)
  useEffect(() => () => generating.current?.abort(), [])
  const generate = () => generation.run(async () => {
    const controller = new AbortController()
    generating.current = controller
    try {
      const result = await request<Proposal>('/maps/draft', {
        method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ scopeId: path.id }), signal: controller.signal,
      })
      if (controller.signal.aborted) return
      setProposal(fromProposal(path, result))
      setEdit('map')
    } catch (error) {
      if (!controller.signal.aborted) throw error
    } finally {
      generating.current = null
    }
  })
  const [addedLibrary, setAddedLibrary] = useState<string>()
  const [overview, setOverview] = useState(false)
  const [selected, setSelected] = useState<string>()
  const [hidden, setHidden] = useState<string[]>([])
  const points = activePoints(path)
  const active = points.find(p => p.id === selected) ?? recommendedPoint(path)
  const [rescheduling, setRescheduling] = useState(false)
  const current = active ? points.indexOf(active) : -1
  function select(point: Point) {
    setSelected(point.id)
    const owner = path.modules.find(m => m.points.some(p => p.id === point.id))
    if (owner) setHidden(hidden.filter(id => id !== owner.id))
  }

  return (
    <div className="content path-page">
      <div className="page-heading">
        <div className="path-header">
          <h1>{path.topic}
            <IconButton disabled={generation.busy} label="编辑路径" onClick={() => setEdit('details')}><Pencil /></IconButton>
          </h1>
          {path.goal && <p>{path.goal}</p>}
        </div>
        <div className="tools path-tools">
          <button className="btn" disabled={generation.busy} onClick={() => setEdit('libraries')}><Link2 />关联资料库</button>
          <button className="btn" onClick={generation.busy ? () => generating.current?.abort() : generate}><WandSparkles />
            {generation.busy ? '取消生成' : path.modules.length ? '重新生成地图' : '生成地图'}
          </button>
        </div>
      </div>
      {generation.busy && <p className="generation-failure muted" role="status">正在根据学习目标拟定地图，确认前不会更改当前路径。</p>}
      {generation.error && <div className="generation-failure"><Problem message={generation.error} retry={generate} /></div>}
      <div className={overview ? 'map-layout full-map' : 'map-layout'}>
        <div className="map">
          <div className="section-heading">
            <div>
              <h2>知识地图</h2>
              <span className="map-count">{path.modules.length} 个模块 · {points.length} 个可学知识点</span>
            </div>
            {!!path.modules.length && <div className="map-actions">
              <div className="map-switch" role="group" aria-label="知识地图视图">
                <button aria-pressed={!overview} onClick={() => setOverview(false)}><ListTree />目录</button>
                <button aria-pressed={overview} onClick={() => setOverview(true)}><Network />全图</button>
              </div>
              <button className="btn compact" disabled={generation.busy} onClick={() => setEdit('map')}><Pencil />编辑地图</button>
            </div>}
          </div>
          {!path.modules.length ? (
            <section className="map-start">
              <span className="symbol"><Waypoints /></span>
              <h3>从第一个模块开始</h3>
              <p>用模块划分学习阶段，再把要掌握的知识点放进模块。</p>
              <button className="btn primary" disabled={generation.busy} onClick={() => setEdit('map')}><Plus />添加模块</button>
            </section>
          ) : overview ? <MapOverview path={path} selectedId={active?.id} onSelect={select} /> : (
            <ol className="module-list">
              {path.modules.map((module, i) => (
                <li key={module.id} className="module">
                  <button className="module-title" aria-expanded={!hidden.includes(module.id)}
                    onClick={() => setHidden(hidden.includes(module.id)
                      ? hidden.filter(id => id !== module.id) : [...hidden, module.id])}>
                    <span className="module-index">{String(i + 1).padStart(2, '0')}</span>
                    <span>{module.title}</span>
                    {hidden.includes(module.id) ? <ChevronRight /> : <ChevronDown />}
                  </button>
                  {!hidden.includes(module.id) && <div className="points">
                    {module.points.map(point => {
                      const Icon = icons[point.type]
                      if (!point.active) return (
                        <a className="point archived-point" key={point.id} href={studyHref(path.id, point.id)}
                          aria-label={point.name + ' · 查看历史'}>
                          <span className="type-icon"><Icon /></span>
                          <span className="point-name">{point.name}</span>
                          <span>已停用</span><span className="link">查看历史</span><ChevronRight />
                        </a>
                      )
                      return (
                        <button className="point" key={point.id}
                          aria-pressed={active?.id === point.id} onClick={() => select(point)}>
                          <span className="type-icon" data-kind={point.type}><Icon /></span>
                          <span className="point-name">{point.name}</span>
                          {point.mastery != null && <span className="point-score">{percentage(point.mastery)}</span>}
                          <span>{point.type}</span>
                          <ChevronRight />
                        </button>
                      )
                    })}
                    {!module.points.length && <p className="muted">空模块，在“编辑地图”中添加知识点。</p>}
                  </div>}
                </li>
              ))}
            </ol>
          )}
        </div>
        <section className="map-tools" aria-label="当前知识点与资料">
          {active ? (
            <div className="selection">
              <div className="selection-label">
                <span><Layers />当前知识点</span>
                <div className="selection-pager">
                  {current + 1} / {points.length}
                  <IconButton label="上一个知识点" disabled={current <= 0} onClick={() => select(points[current - 1])}><ArrowUp /></IconButton>
                  <IconButton label="下一个知识点" disabled={current >= points.length - 1} onClick={() => select(points[current + 1])}><ArrowDown /></IconButton>
                </div>
              </div>
              <h2>{active.name}</h2>
              <div className="point-progress">
                <span className="tag green">{active.type}</span>
                <span>掌握度 {percentage(active.mastery)}{active.mastered && ' · 已掌握'}</span>
              </div>
              {active.mastery != null && <progress aria-label="掌握度" max={1} value={active.mastery} />}
              {active.dueAt && <div className="point-date"><CalendarClock /><span>复习 {formatTime(active.dueAt)}</span>
                {active.roundId && <button className="link" onClick={() => setRescheduling(true)}>改期</button>}
              </div>}
              <div className="study-actions">
                <a className="btn primary" href={studyHref(path.id, active.id)}><MessageSquareText />向导师提问</a>
                <a className="btn" href={studyHref(path.id, active.id, 'coach')}><Route />学习教练</a>
                <a className="btn" href={studyHref(path.id, active.id, 'practice')}><BookOpenCheck />题卡练习</a>
              </div>
            </div>
          ) : points.length ? <div className="draft-hint"><BookOpenCheck /><div><strong>已掌握全部知识点</strong>
            <p>在地图中选择一个知识点继续学习或练习。</p>
          </div></div> : <div className="draft-hint"><Boxes /><div><strong>路径草稿</strong>
            <p>有了可学知识点，就能在这里选点查找资料。</p>
          </div></div>}
          <Resources key={path.revision + ':' + active?.id} path={path} point={active} link={id => { generating.current?.abort(); setAddedLibrary(id); setEdit('libraries') }} />
        </section>
      </div>
      {rescheduling && active?.dueAt && active.roundId &&
        <Reschedule item={{ scopeId: path.id, roundId: active.roundId, pointName: active.name, dueAt: active.dueAt }}
          onClose={() => setRescheduling(false)} />}
      {edit && <Editor path={path} mode={edit} proposal={proposal} addedLibrary={addedLibrary}
        onClose={() => { setEdit(undefined); setAddedLibrary(undefined); setProposal(undefined); generation.setError('') }} />}
    </div>
  )
}

function Resources({ path, point, link }: { path: Path; point?: Point; link: (id?: string) => void }) {
  const { libraries, newLibrary, notify } = useWorkspace()
  const linked = libraries.filter(l => path.libraryIds.includes(l.id))
  const [query, setQuery] = useState(point?.name || '')
  const [result, setResult] = useState<SearchResult>()
  const [hit, setHit] = useState<Hit>()
  const { busy, run, error, setError } = useAction()
  function search(event: FormEvent) {
    event.preventDefault()
    if (!query.trim()) return setError('请填写检索内容。')
    setResult(undefined)
    void run(async () => {
      setResult(await send<SearchResult>('/paths/' + key(path.id) + '/search', { query: query.trim() }))
    })
  }
  return (
    <div className="resources">
      <h3><LibraryBig />关联资料库</h3>
      {!linked.length ? <>
        <p>关联一个资料库，就可以在这条路径里检索讲义和笔记。</p>
        {libraries.length
          ? <button className="link" onClick={() => link()}><Link2 />选择资料库</button>
          : <button className="link" onClick={() => newLibrary(lib => {
              notify('资料库已创建，请保存关联')
              link(lib.id)
            })}><Plus />新建资料库</button>}
      </> : <>
        <div className="linked-libraries">
          {linked.map(lib => <a href={libraryHref(lib.id)} key={lib.id}><BookOpen /><span>{lib.name}</span><ChevronRight /></a>)}
        </div>
        <form onSubmit={search} className="query">
          <input className="input" type="search" aria-label="检索关联资料" value={query} maxLength={2000}
            onChange={e => { setQuery(e.target.value); setResult(undefined); setError('') }}
            placeholder="输入关键词" disabled={busy} />
          <button type="submit" className="btn primary" disabled={busy}><Search />{busy ? '检索中…' : '检索'}</button>
        </form>
        <Problem message={error} />
        {result && <div className="search-results" role="status">
          <small>{result.method === 'KEYWORD' ? '已改用关键词检索' : '向量检索'} · {result.hits.length} 个片段</small>
          {!result.hits.length && <p>资料库中未找到相关内容。请换个关键词，或检查资料是否已生效。</p>}
          {result.hits.map(item => <button key={item.versionId + ':' + item.chunkId} onClick={() => setHit(item)}>
            <span>{linked.find(lib => lib.id === item.libraryId)?.name} · {position(item)}<ChevronRight /></span>
            <span>{item.text}</span>
          </button>)}
        </div>}
        {hit && <SourceDialog hit={hit} libraryName={linked.find(lib => lib.id === hit.libraryId)?.name}
          onClose={() => setHit(undefined)} onUnavailable={() => setResult(undefined)} />}
      </>}
    </div>
  )
}
