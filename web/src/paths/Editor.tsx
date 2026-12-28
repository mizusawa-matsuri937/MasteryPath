import { useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, Check, CircleMinus, CirclePlus, Layers, Plus, Trash2, Undo2 } from 'lucide-react'
import { ApiError, key, request, send } from '../api'
import { useAction, useLeaveGuard } from '../components/hooks'
import { Confirm, IconButton, Modal, Problem } from '../components/ui'
import { pointTypes, type Path, type PointType } from '../model'
import { useWorkspace } from '../workspace'
import { Metadata } from './Home'
import { blankModule, blankPoint, draftOf, move, payload, summarize, type Draft, type DraftModule, type DraftPoint } from './draft'

export type EditMode = 'details' | 'map' | 'libraries'
const titles = { details: '编辑路径', map: '编辑知识地图', libraries: '关联资料库' }

export function Editor({ path, mode, addedLibrary, proposal, onClose }: {
  path: Path; mode: EditMode; addedLibrary?: string; proposal?: Draft; onClose: () => void
}) {
  const { updatePath, notify, libraries } = useWorkspace()
  const [draft, setDraft] = useState(() => {
    if (proposal) return proposal
    const fields = draftOf(path, mode === 'map')
    if (addedLibrary && !fields.libraryIds.includes(addedLibrary)) {
      fields.libraryIds = [...fields.libraryIds, addedLibrary]
    }
    return fields
  })
  const [generated, setGenerated] = useState(!!proposal)
  const [confirmReplacement, setConfirmReplacement] = useState(false)
  const [latest, setLatest] = useState<Path>()
  const [conflict, setConflict] = useState(false)
  const { error, setError, busy, run } = useAction()
  const changes = mode === 'map' ? summarize(path, draft) : []
  useLeaveGuard(JSON.stringify(payload(draft)) !== JSON.stringify(payload(draftOf(path))))

  const retired = changes.filter(change => change.startsWith('停用'))
  function save(event: FormEvent) {
    event.preventDefault()
    if (conflict) return
    const data = payload(draft)
    if (!data.topic) return setError('请填写学习主题。')
    if (data.modules.some(m => !m.title)) return setError('请为每个模块填写名称。')
    if (data.modules.some(m => m.points.some(p => !p.name))) return setError('请填写知识点名称，或移除空白知识点。')
    if (generated && retired.length) return setConfirmReplacement(true)
    persist()
  }
  function persist() {
    setConfirmReplacement(false)
    const data = payload(draft)
    void run(async () => {
      try {
        const result = await send<Path>('/paths/' + key(path.id), data, 'PUT')
        updatePath(result)
        onClose()
        notify(mode === 'map' ? '知识地图已保存' : '路径已更新')
      } catch (error) {
        if (error instanceof ApiError && error.code === 'REVISION_CONFLICT') setConflict(true)
        throw error
      }
    })
  }

  const fetchLatest = () => run(async () => {
    setLatest(await request<Path>('/paths/' + key(path.id)))
    requestAnimationFrame(() => document.querySelector<HTMLElement>('.latest')?.scrollIntoView?.({ block: 'start' }))
  })
  function loadLatest() {
    if (!latest) return
    updatePath(latest)
    setGenerated(false)
    setDraft(draftOf(latest))
    setConflict(false)
    setLatest(undefined)
    setError('')
  }

  return (
    <Modal title={generated ? '确认地图草稿' : titles[mode]} busy={busy} size={mode === 'map' ? 'wide' : ''} onClose={onClose}>
      <form onSubmit={save}>
        <div className="modal-body">
          {generated && <section className="proposal-summary" tabIndex={-1} data-initial>
            <strong>AI 生成 · 尚未保存</strong>
            <div>{changes.length ? '调整下方名称与顺序后，确认保存才会更改地图。' : '本次草稿与原地图相同。'}</div>
            {retired.length > 0 && <p>有 {retired.length} 个旧知识点将在确认后停用。可点击对应的恢复按钮保留。</p>}
            {!!changes.length && <details>
              <summary>查看 {changes.length} 项差异</summary>
              <ul>{changes.map((change, i) => <li key={i}>{change}</li>)}</ul>
            </details>}
          </section>}
          <fieldset disabled={busy}>
            {mode === 'map'
              ? <MapFields modules={draft.modules} onChange={modules => setDraft({ ...draft, modules })} />
              : <Metadata value={draft} onChange={fields => setDraft({ ...draft, ...fields })}
                  linkOnly={mode === 'libraries'} initialFocus />}
          </fieldset>
          {!generated && changes.length > 0 && <details className="diff">
            <summary>查看 {changes.length} 项修改</summary>
            <ul>{changes.map((change, i) => <li key={i}>{change}</li>)}</ul>
          </details>}
          {latest && (
            <section className="latest">
              <h3>最新版本 · {latest.topic}</h3>
              <p>{latest.goal}</p>
              {latest.modules.map(m => <p key={m.id}>
                <strong>{m.title}</strong> · {m.points.map(p => p.name + (p.active ? '' : '（停用）')).join('、') || '空模块'}
              </p>)}
              <p>关联资料库　{latest.libraryIds.map(id => libraries.find(l => l.id === id)?.name || '新增资料库').join('、') || '无'}</p>
              <p>载入后会放弃当前未保存的修改，请先复制需要保留的内容。</p>
              <button type="button" className="btn" onClick={loadLatest}>放弃修改并载入新版</button>
            </section>
          )}
        </div>
        <Problem message={error || (conflict ? '这条路径已更新，请核对最新版本。' : '')} />
        <div className="modal-footer">
          {mode === 'map' && <small>{draft.modules.length} 个模块 · {draft.modules.flatMap(m => m.points).filter(p => p.active).length} 个可学知识点</small>}
          <button disabled={busy} className="btn" type="button" onClick={onClose}>取消</button>
          {conflict
            ? <button className="btn primary" type="button" disabled={busy} onClick={fetchLatest}>重新读取</button>
            : <button className="btn primary" type="submit" disabled={busy}><Check />{busy ? '保存中…' : '保存修改'}</button>}
        </div>
      </form>
      {confirmReplacement && <Confirm title="确认停用旧知识点？" submit="确认停用并保存" busy={busy}
        onClose={() => setConfirmReplacement(false)} onConfirm={persist}>
        以下知识点将停止练习并撤销当前排期，历史作答仍保留。
        <ul>{retired.map((item, i) => <li key={i}>{item}</li>)}</ul>
      </Confirm>}
    </Modal>
  )
}

function Reorder({ index, count, name, onMove }: {
  index: number; count: number; name: string; onMove: (step: -1 | 1) => void
}) {
  return (
    <div className="reorder">
      <IconButton label={'上移' + name} disabled={!index} onClick={() => onMove(-1)}><ArrowUp /></IconButton>
      <IconButton label={'下移' + name} disabled={index + 1 === count} onClick={() => onMove(1)}><ArrowDown /></IconButton>
    </div>
  )
}

type Question = { title: string; explanation: string; submit: string; confirm: () => void }

function MapFields({ modules, onChange }: { modules: DraftModule[]; onChange: (values: DraftModule[]) => void }) {
  const [question, setQuestion] = useState<Question>()
  const focus = (id: string) => requestAnimationFrame(() => document.getElementById('draft-' + id)?.focus())

  function addModule() {
    const module = blankModule()
    onChange([...modules, module])
    focus(module.uiKey)
  }

  return (
    <div className="map-fields">
      <p className="muted">按学习顺序排列模块和知识点。模块可以先留空，保存后仍能补充。</p>
      {modules.map((m, i) => {
        const change = (item: DraftModule) => onChange(modules.map((v, j) => i === j ? item : v))
        const setPoints = (points: DraftPoint[]) => change({ ...m, points })
        const addPoint = () => {
          const point = blankPoint()
          setPoints([...m.points, point])
          focus(point.uiKey)
        }
        const locked = m.points.some(p => p.id)
        return (
          <section key={m.uiKey} className="edit-module">
            <div className="edit-title">
              <span className="module-index">{String(i + 1).padStart(2, '0')}</span>
              <input type="text" className="input" maxLength={120} placeholder="模块名称" value={m.title}
                data-initial={i === 0 || undefined} id={'draft-' + m.uiKey}
                aria-label={'模块 ' + (i + 1) + ' 名称'}
                onKeyDown={e => {
                  if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); addPoint() }
                }} onChange={e => change({ ...m, title: e.target.value })} />
              <Reorder index={i} count={modules.length} name={'模块 ' + (i + 1)}
                onMove={step => onChange(move(modules, i, step))} />
              <IconButton label={locked ? '模块中有已存知识点，请逐个停用' : '删除模块 ' + (i + 1)}
                disabled={locked} onClick={() => setQuestion({
                  title: '删除这个模块？', explanation: '模块及其中尚未保存的知识点将从草稿中移除。取消编辑仍会恢复原图。',
                  submit: '删除模块', confirm: () => onChange(modules.filter(v => v !== m)),
                })}><Trash2 /></IconButton>
            </div>
            {m.points.map((p, j) => {
              const pointNo = (i + 1) + '.' + (j + 1)
              const changePoint = (value: Partial<DraftPoint>) =>
                setPoints(m.points.map(item => item === p ? { ...item, ...value } : item))
              const remove = () => setQuestion({
                title: p.id ? '停用“' + p.name + '”？' : '移除这个知识点？',
                explanation: p.id ? '保存后将撤销当前复习排期，历史作答仍保留。若没有其他可学知识点，这条路径将回到草稿状态。'
                  : '这个尚未保存的知识点将从草稿中移除。',
                submit: p.id ? '确认停用' : '移除知识点',
                confirm: () => p.id ? changePoint({ active: false }) : setPoints(m.points.filter(v => v !== p)),
              })
              return (
                <div key={p.uiKey} className={'edit-point' + (p.active ? '' : ' inactive')}>
                  <span className="point-index">{pointNo}</span>
                  <input type="text" className="input" id={'draft-' + p.uiKey} maxLength={120} placeholder="知识点名称"
                    aria-label={'知识点 ' + pointNo + ' 名称'} value={p.name} disabled={!p.active}
                    onKeyDown={e => {
                      if (e.key === 'Enter' && !e.nativeEvent.isComposing) { e.preventDefault(); addPoint() }
                    }} onChange={e => changePoint({ name: e.target.value })} />
                  {p.active ? <select className="input point-type" value={p.type} aria-label={'知识点 ' + pointNo + ' 类型'}
                    onChange={e => changePoint({ type: e.target.value as PointType })}>
                    {pointTypes.map(type => <option key={type}>{type}</option>)}
                  </select> : <span className="tag">已停用</span>}
                  <Reorder index={j} count={m.points.length} name={'知识点 ' + pointNo}
                    onMove={step => setPoints(move(m.points, j, step))} />
                  {p.active
                    ? <IconButton label={(p.id ? '停用' : '移除') + '知识点 ' + pointNo} onClick={remove}><CircleMinus /></IconButton>
                    : <IconButton label={'恢复知识点 ' + pointNo} onClick={() => changePoint({ active: true })}><Undo2 /></IconButton>}
                </div>
              )
            })}
            <button type="button" className="link add-point" onClick={addPoint}><Plus />添加知识点</button>
          </section>
        )
      })}
      <button type="button" className="btn add-module" onClick={addModule}>
        {modules.length ? <CirclePlus /> : <Layers />} 添加模块
      </button>
      {question && <Confirm title={question.title} submit={question.submit} onClose={() => setQuestion(undefined)}
        onConfirm={() => { question.confirm(); setQuestion(undefined) }}>{question.explanation}</Confirm>}
    </div>
  )
}
