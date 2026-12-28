import { useState, type FormEvent } from 'react'
import { ArrowRight, BookOpen, CalendarClock, Check, ChevronRight, LibraryBig, Map, Plus, Search } from 'lucide-react'
import { send } from '../api'
import { useAction, useLeaveGuard } from '../components/hooks'
import { Modal, Problem } from '../components/ui'
import { activePoints, formatDate, libraryHref, pathHref, type Path, type PathFields } from '../model'
import { useWorkspace } from '../workspace'

export function Home() {
  const { paths, libraries, newPath, newLibrary, reviews } = useWorkspace()
  const [query, setQuery] = useState('')
  const matches = paths.filter(p => (p.topic + ' ' + p.goal).toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <div className="content home">
      {!!reviews.value?.items.length && <a href="#/reviews" className="review-banner">
        <CalendarClock /><span>{reviews.value.items.length} 个知识点到期，可以开始复习</span><ArrowRight />
      </a>}
      {!paths.length ? (
        <section className="first-path">
          <div className="intro">
            <h1>今天想学什么？</h1>
            <p>从一个主题开始，把想学的内容整理成一张知识地图。</p>
          </div>
          <img className="trail" src="/trail.svg" alt="" />
          <CreateForm />
        </section>
      ) : (
        <>
          <div className="page-heading">
            <div>
              <h1>我的学习路径</h1>
              <p>{paths.length} 条路径 · {paths.reduce((n, p) => n + activePoints(p).length, 0)} 个可学知识点</p>
            </div>
            <button type="button" className="btn primary" onClick={() => newPath()}><Plus />新建路径</button>
          </div>
          {paths.length > 5 && <label className="input-icon"><Search />
            <input className="input" type="search" aria-label="筛选路径" placeholder="搜索主题和目标"
              value={query} onChange={e => setQuery(e.target.value)} />
          </label>}
          <div className="path-table">
            {matches.map(p => {
              const points = activePoints(p)
              const count = points.length
              const mastered = points.filter(point => point.mastered).length
              return (
                <a className="path-item" key={p.id} href={pathHref(p.id)}>
                  <span className="symbol"><Map /></span>
                  <div className="path-info">
                    <h3 className="truncate">{p.topic}</h3>
                    <p className="truncate">{p.goal || (p.createdAt ? formatDate(p.createdAt) + ' 创建' : '未设置目标')}</p>
                  </div>
                  <span className="path-numbers">{p.modules.length} 个模块 <i /> {count} 个知识点</span>
                  <span className={'tag ' + (count ? 'green' : '')}>{count ? mastered + ' 已掌握' : '草稿'}</span>
                  <ChevronRight />
                </a>
              )
            })}
            {!matches.length && <p className="muted">没有找到匹配的路径。</p>}
          </div>
        </>
      )}
      <section className="home-libraries">
        <div className="section-heading">
          <h2>我的资料库</h2>
          {libraries.length > 0 && <a href="#/libraries" className="link">全部资料库<ChevronRight /></a>}
        </div>
        {!libraries.length ? (
          <div className="library-prompt">
            <span className="symbol"><LibraryBig /></span>
            <div>
              <h3>有现成的讲义或笔记？</h3>
              <p>建库后上传 PDF、TXT 或 Markdown，关联路径就能按知识点查找。</p>
            </div>
            <button type="button" className="btn" onClick={() => newLibrary()}><Plus />新建资料库</button>
          </div>
        ) : (
          <div className="library-shortcuts">
            {libraries.slice(0, 5).map(l => <a key={l.id} href={libraryHref(l.id)} className="btn">
              <BookOpen /><span className="truncate">{l.name}</span>
            </a>)}
            <button className="link" onClick={() => newLibrary()}><Plus />新建资料库</button>
          </div>
        )}
      </section>
    </div>
  )
}

export function NewPath({ libraryId, onClose }: { libraryId?: string; onClose: () => void }) {
  const [saving, setSaving] = useState(false)
  return (
    <Modal title="新建学习路径" busy={saving} onClose={onClose}>
      <CreateForm libraryId={libraryId} onClose={onClose} onSaving={setSaving} />
    </Modal>
  )
}

function CreateForm({ libraryId, onClose, onSaving }: {
  libraryId?: string; onClose?: () => void; onSaving?: (busy: boolean) => void
}) {
  const { updatePath, notify } = useWorkspace()
  const [fields, setFields] = useState<PathFields>({ topic: '', goal: '', libraryIds: libraryId ? [libraryId] : [] })
  const { error, setError, busy, run } = useAction()
  useLeaveGuard(busy)
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!fields.topic.trim()) {
      setError('请填写学习主题。')
      return
    }
    onSaving?.(true)
    void run(async () => {
      const path = await send<Path>('/paths', { ...fields, topic: fields.topic.trim(), goal: fields.goal.trim() })
      onClose?.()
      updatePath(path)
      location.hash = pathHref(path.id)
      notify('路径已创建')
    }).finally(() => onSaving?.(false))
  }
  return (
    <form onSubmit={submit} className={onClose ? '' : 'first-form'}>
      <div className={onClose ? 'modal-body' : ''}>
        <fieldset disabled={busy}>
          <Metadata value={fields} onChange={setFields} initialFocus={!!onClose} />
        </fieldset>
        <Problem message={error} />
      </div>
      <div className={onClose ? 'modal-footer' : 'first-actions'}>
        {onClose && <button type="button" className="btn" onClick={onClose} disabled={busy}>取消</button>}
        <button type="submit" className="btn primary" disabled={busy}>
          {busy ? '正在创建…' : '创建路径'}<ArrowRight />
        </button>
      </div>
    </form>
  )
}

export function Metadata({ value, onChange, initialFocus, linkOnly = false }: {
  value: PathFields; onChange: (value: PathFields) => void; initialFocus?: boolean; linkOnly?: boolean
}) {
  const { libraries, newLibrary } = useWorkspace()
  const { libraryIds } = value
  const available = new Set(libraries.map(l => l.id))
  const missing = libraryIds.filter(id => !available.has(id))
  function toggle(id: string) {
    onChange({ ...value, libraryIds: libraryIds.includes(id)
      ? libraryIds.filter(current => current !== id) : [...libraryIds, id] })
  }
  return (
    <div className="form-stack">
      {!linkOnly && <>
        <label className="field">
          <span>学习主题</span>
          <input type="text" className="input" maxLength={120} data-initial={initialFocus || undefined}
            placeholder="例如，操作系统" aria-required="true" value={value.topic}
            onChange={e => onChange({ ...value, topic: e.target.value })} />
        </label>
        <label className="field">
          <span>学习目标 <small>选填</small></span>
          <textarea className="input" maxLength={2000} rows={2} value={value.goal}
            placeholder="希望学完后能做什么？" onChange={e => onChange({ ...value, goal: e.target.value })} />
        </label>
      </>}
      {(libraries.length > 0 || linkOnly || missing.length > 0) && <div className="field">
        <span>关联资料库 <small>可多选</small></span>
        <div className="choices">
          {libraries.map(lib => <label key={lib.id} className={'choice ' + (libraryIds.includes(lib.id) ? 'chosen' : '')}>
            <input type="checkbox" checked={libraryIds.includes(lib.id)} onChange={() => toggle(lib.id)} />
            <span className="truncate">{lib.name}</span>
            {libraryIds.includes(lib.id) && <Check />}
          </label>)}
          {missing.map(id => <button type="button" className="link red" key={id} onClick={() => toggle(id)}>移除不可用的关联</button>)}
          <button type="button" className="link" onClick={() => newLibrary(lib => toggle(lib.id))}><Plus />新建资料库</button>
        </div>
        {linkOnly && <small>解除关联只会移除这条路径里的检索入口，原件和其他路径不受影响。</small>}
      </div>}
    </div>
  )
}
