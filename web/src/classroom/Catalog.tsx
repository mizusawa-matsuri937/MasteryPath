import { useState, type FormEvent } from 'react'
import { ArrowDown, ArrowUp, BookOpen, ChevronRight, CircleMinus, FileInput, Pencil, Plus, Trash2, Undo2 } from 'lucide-react'
import { key, send } from '../api'
import { useLeaveGuard, useResource } from '../components/hooks'
import { Confirm, IconButton, Loading, Modal, Problem } from '../components/ui'
import { pointTypes, type Library, type List, type Material, type PointType } from '../model'
import { percentage } from '../study/types'
import { activeTopics, coursePath, Refresh, studyLink, useCourseAction, type Catalog, type Chapter, type ClassroomCourse, type Section, type Topic } from './common'

export function CourseCatalog({ course, onProgress }: { course: ClassroomCourse; onProgress: () => void }) {
  const base = coursePath(course.id)
  const { value, error, reload } = useResource<Catalog>(base + '/catalog')
  const [mode, setMode] = useState<'edit' | 'import'>()
  const [draft, setDraft] = useState<Catalog>()
  const [notice, setNotice] = useState('')
  const student = course.role === 'STUDENT'
  const close = () => { setMode(undefined); setDraft(undefined) }
  const refresh = () => { close(); setNotice(''); reload() }
  if (error) return <Problem message={error} retry={refresh} />
  if (!value) return <Loading>正在读取课程目录…</Loading>
  return (
    <>
      <header className="cr-heading">
        <div>
          <h2>课程目录</h2>
          <p>{value.chapters.length} 章 · {activeTopics(value).length} 个可学知识点</p>
        </div>
        <div className="cr-actions">
          <Refresh label="刷新课程目录" onClick={refresh} />
          {!student && <>
            <button className="btn" onClick={() => setMode('import')}><FileInput />从课件导入</button>
            <button className="btn primary" onClick={() => setMode('edit')}><Pencil />编辑目录</button>
          </>}
        </div>
      </header>
      {notice && <p role="status" className="cr-notice">{notice}</p>}
      {!value.chapters.length && <div className="cr-empty"><BookOpen />
        <p>{student ? '本班还没有发布课程目录。' : '可以从课件导入目录，也可以手动添加章、节和知识点。'}</p>
      </div>}
      {value.chapters.map((chapter, i) => (
        <details key={chapter.id ?? i} className="cr-chapter" open>
          <summary><ChevronRight /><span>第 {i + 1} 章</span>{chapter.title}</summary>
          {!chapter.sections.length && <small>本章还没有小节。</small>}
          {chapter.sections.map((section, j) => (
            <section key={section.id ?? j}>
              <h3><span>{i + 1}.{j + 1}</span> {section.title}</h3>
              {!section.points.length && <small>本节还没有知识点。</small>}
              {section.points.map(point => (
                <div key={point.id} className="cr-topic">
                  <span className="tag">{point.type}</span>
                  <span>{point.name}</span>
                  {!point.active && <small>已停用</small>}
                  {student && point.id && <>
                    {point.active && <small>{point.mastered ? '已掌握 · ' : ''}{percentage(point.mastery)}</small>}
                    <a className="link" aria-label={(point.active ? '开始学习' : '查看历史') + ' ' + point.name}
                      href={studyLink(course.id, point.id)}>
                      {point.active ? '开始学习' : '查看历史'}<ChevronRight />
                    </a>
                  </>}
                </div>
              ))}
            </section>
          ))}
        </details>
      ))}
      {!student && mode === 'import' && <OutlineImport base={base} close={close} denied={refresh}
        accept={next => { setDraft(next); setMode('edit') }} />}
      {!student && mode === 'edit' && <Editor base={base} initial={draft ?? value} imported={!!draft}
        close={close} denied={refresh} accept={() => {
          refresh()
          setNotice('课程目录已更新。')
          onProgress()
        }} />}
    </>
  )
}

type EditProps = {
  base: string
  close: () => void
  denied: () => void
  accept: (value: Catalog) => void
}

function OutlineImport({ base, close, accept, denied }: EditProps) {
  const [fromLibrary, setFromLibrary] = useState(false)
  const [text, setText] = useState('')
  const [library, setLibrary] = useState('')
  const [versionId, setVersionId] = useState('')
  const libraries = useResource<List<Library>>(fromLibrary ? base + '/libraries' : null)
  const selected = library || libraries.value?.items[0]?.id
  const files = useResource<List<Material>>(fromLibrary && selected ? '/libraries/' + key(selected) + '/documents' : null)
  const options = files.value?.items.filter(v => v.activeVersionId)
  const { busy, run, error, setError } = useCourseAction(denied)
  function preview(e: FormEvent) {
    e.preventDefault()
    if (fromLibrary ? !versionId : !text.trim()) return setError('请选择课件或填写目录。')
    void run(() => send<Catalog>(base + '/catalog/preview', fromLibrary ? { versionId } : { text }), accept)
  }
  return (
    <Modal title="从课件导入" onClose={close} busy={busy}>
      <form onSubmit={preview}>
        <div className="modal-body">
          <fieldset className="form-stack" disabled={busy}>
            <div className="cr-actions">
              {['粘贴目录', '选择课程资料'].map((label, i) => (
                <button key={label} type="button" className="btn compact" aria-pressed={fromLibrary === !!i}
                  onClick={() => { setFromLibrary(!!i); setError('') }}>{label}</button>
              ))}
            </div>
            {fromLibrary ? <>
              <Problem message={libraries.error} retry={libraries.reload} />
              {libraries.loading && <Loading />}
              {libraries.value && (libraries.value.items.length ? (
                <label className="field"><span>课程资料库</span>
                  <select className="input" value={selected} onChange={e => { setLibrary(e.target.value); setVersionId('') }}>
                    {libraries.value.items.map(lib => <option key={lib.id} value={lib.id}>{lib.name}</option>)}
                  </select>
                </label>
              ) : <p className="muted">暂无课程资料库，可以粘贴目录生成草稿。</p>)}
              <Problem message={files.error} retry={files.reload} />
              {files.loading && <Loading />}
              {options && (options.length ? (
                <label className="field"><span>课件</span>
                  <select className="input" value={versionId} onChange={e => setVersionId(e.target.value)}>
                    <option value="">请选择已生效的课件</option>
                    {options.map(v => <option key={v.documentId} value={v.activeVersionId!}>{v.name} · 版本 {v.activeVersionNumber}</option>)}
                  </select>
                </label>
              ) : <p className="muted">该库暂无已生效课件。</p>)}
            </> : (
              <label className="field"><span>课件目录</span>
                <textarea className="input" data-initial rows={7} maxLength={100000} value={text}
                  placeholder={'进程管理 / 基本概念 / 进程状态\n进程管理 / 处理器调度 / 进程调度'}
                  onChange={e => setText(e.target.value)} />
                <small>每行按章、节、知识点填写，用斜线或制表符分隔。也可以粘贴 Markdown 标题与列表。</small>
              </label>
            )}
            <small>先在原目录上生成草稿，调整并确认后才会保存。</small>
          </fieldset>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={close}>取消</button>
          <button className="btn primary" disabled={busy}>{busy ? '正在生成…' : '预览草稿'}</button>
        </div>
      </form>
    </Modal>
  )
}

const newPoint = (): Topic => ({ name: '', type: '概念', active: true })
const newSection = (): Section => ({ title: '', points: [newPoint()] })
const newChapter = (): Chapter => ({ title: '', sections: [newSection()] })
const writable = (chapters: Chapter[]) => chapters.map(c => ({
  id: c.id, title: c.title.trim(), sections: c.sections.map(s => ({
    id: s.id, title: s.title.trim(), points: s.points.map(p => ({
      id: p.id, name: p.name.trim(), type: p.type, active: p.active,
    })),
  })),
}))

function Moves<T>({ label, values, index, remove, update }: {
  label: string; values: T[]; index: number; remove: boolean; update: (items: T[]) => void
}) {
  function move(to: number) {
    const next = [...values]
    const [item] = next.splice(index, 1)
    next.splice(to, 0, item)
    update(next)
  }
  return (
    <div className="cr-moves">
      <IconButton disabled={!index} label={'上移' + label} onClick={() => move(index - 1)}><ArrowUp /></IconButton>
      <IconButton disabled={index === values.length - 1} label={'下移' + label} onClick={() => move(index + 1)}><ArrowDown /></IconButton>
      {remove && <IconButton label={'移除' + label} onClick={() => update(values.filter((_, i) => i !== index))}><Trash2 /></IconButton>}
    </div>
  )
}

function Editor({ base, initial, imported, close, denied, accept }: EditProps & { initial: Catalog; imported: boolean }) {
  const [chapters, setChapters] = useState(initial.chapters.length ? initial.chapters : [newChapter()])
  const [pause, setPause] = useState<{ name: string; confirm: () => void }>()
  const { error, setError, busy, run } = useCourseAction(denied)
  useLeaveGuard(imported || chapters !== initial.chapters)
  function save(e: FormEvent) {
    e.preventDefault()
    const data = writable(chapters)
    if (data.some(c => !c.title || c.sections.some(s => !s.title || s.points.some(p => !p.name)))) {
      return setError('请补全章、节和知识点名称，或移除尚未填写的行。')
    }
    void run(() => send<Catalog>(base + '/catalog', { revision: initial.revision, chapters: data }, 'PUT'), accept)
  }

  return (
    <Modal title={imported ? '核对课件目录草稿' : '编辑课程目录'} onClose={close} busy={busy} size="wide">
      <form onSubmit={save}>
        <div className="modal-body">
          <fieldset disabled={busy} className="cr-outline">
            <p className="muted">已保存的知识点可以改名、排序和停用。仍被有效作业使用的知识点需要保留。</p>
            {chapters.map((c, i) => {
              const update = (value: Partial<Chapter>) => setChapters(chapters.map(item => item === c ? { ...item, ...value } : item))
              const change = (sections: Section[]) => update({ sections })
              const chapter = '第' + (i + 1) + '章'
              return (
                <section className="cr-edit-chapter" key={c.id ?? i}>
                  <div className="cr-edit-row">
                    <strong>{chapter}</strong>
                    <input className="input" placeholder="章名称" aria-label={chapter + '名称'} data-initial={!i || undefined}
                      value={c.title} maxLength={120} onChange={e => update({ title: e.target.value })} />
                    <Moves values={chapters} index={i} update={setChapters} label={chapter}
                      remove={!c.sections.some(s => s.points.some(p => p.id))} />
                  </div>
                  {c.sections.map((s, j) => {
                    const section = chapter + '第' + (j + 1) + '节'
                    const set = (value: Partial<Section>) => change(c.sections.map(item => item === s ? { ...item, ...value } : item))
                    const setPoints = (points: Topic[]) => set({ points })
                    return (
                      <div className="cr-edit-section" key={s.id ?? j}>
                        <div className="cr-edit-row">
                          <strong>{i + 1}.{j + 1}</strong>
                          <input className="input" aria-label={section + '名称'} value={s.title} placeholder="节名称"
                            maxLength={120} onChange={e => set({ title: e.target.value })} />
                          <Moves values={c.sections} index={j} update={change} label={section} remove={!s.points.some(p => p.id)} />
                        </div>
                        {s.points.map((p, k) => {
                          const number = [i + 1, j + 1, k + 1].join('.')
                          const label = '知识点 ' + number
                          const patch = (v: Partial<Topic>) => setPoints(s.points.map(item => item === p ? { ...item, ...v } : item))
                          return (
                            <div key={p.id ?? k} className="cr-edit-row">
                              <small>{number}</small>
                              <input className="input" aria-label={label + ' 名称'} placeholder="知识点名称" value={p.name}
                                maxLength={120} disabled={!p.active} onChange={e => patch({ name: e.target.value })} />
                              {p.active ? <select className="input" aria-label={label + ' 类型'} value={p.type}
                                onChange={e => patch({ type: e.target.value as PointType })}>
                                {pointTypes.map(t => <option key={t}>{t}</option>)}
                              </select> : <span className="tag">已停用</span>}
                              <Moves values={s.points} label={label} index={k} update={setPoints} remove={!p.id} />
                              {p.id && (p.active
                                ? <IconButton label={'停用' + label} onClick={() => setPause({ name: p.name, confirm: () => patch({ active: false }) })}><CircleMinus /></IconButton>
                                : <IconButton label={'恢复' + label} onClick={() => patch({ active: true })}><Undo2 /></IconButton>)}
                            </div>
                          )
                        })}
                        <button className="link" type="button" onClick={() => setPoints([...s.points, newPoint()])}><Plus />添加知识点</button>
                      </div>
                    )
                  })}
                  <button className="link" type="button" onClick={() => change([...c.sections, newSection()])}><Plus />添加节</button>
                </section>
              )
            })}
            <button className="btn" type="button" onClick={() => setChapters([...chapters, newChapter()])}><Plus />添加章</button>
          </fieldset>
        </div>
        <Problem message={error} />
        <div className="modal-footer">
          <small>{chapters.length} 章 · {chapters.flatMap(c => c.sections).length} 节</small>
          <button type="button" className="btn" disabled={busy} onClick={close}>取消</button>
          <button className="btn primary" disabled={busy}>{busy ? '保存中…' : '确认保存'}</button>
        </div>
      </form>
      {pause && <Confirm title={'停用“' + pause.name + '”？'} submit="确认停用" onClose={() => setPause(undefined)}
        onConfirm={() => { pause.confirm(); setPause(undefined) }}>
        保存后会撤销该点的当前复习排期并结束相关教练练习。历史作答仍然保留。
      </Confirm>}
    </Modal>
  )
}
