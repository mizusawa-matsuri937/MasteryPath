import { useState, type FormEvent } from 'react'
import { Download, FileSpreadsheet, Pencil, Plus, Search } from 'lucide-react'
import { download, key, send } from '../api'
import { useLeaveGuard, useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import type { List } from '../model'
import { kindLabels } from '../study/Card'
import { MathText } from '../study/MathText'
import type { CardKind } from '../study/types'
import { activeTopics, courseHref, coursePath, Refresh, useCourseAction, type BankCard, type Catalog, type Question } from './common'
import './bank.css'

type Preview = {
  valid: boolean
  previewId: string | null
  errors: { row: number; message: string }[]
  items: (Question & { row: number; pointName: string })[]
}

export function Bank({ id }: { id: string }) {
  const path = coursePath(id) + '/bank'
  const list = useResource<List<BankCard>>(path)
  const catalog = useResource<Catalog>(coursePath(id) + '/catalog')
  const [editing, setEditing] = useState<BankCard | 'new' | 'import'>()
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('')
  const [notice, setNotice] = useState('')
  const [limit, setLimit] = useState(25)
  function reload() {
    setEditing(undefined)
    setNotice('')
    list.reload()
    catalog.reload()
  }
  const file = useCourseAction(reload)
  const close = () => setEditing(undefined)
  function done(message: string) {
    reload()
    setQuery('')
    setFilter('')
    setNotice(message)
  }
  if (list.error || catalog.error) return <Problem message={list.error || catalog.error} retry={reload} />
  if (!list.value || !catalog.value) return <Loading>正在读取课程题库…</Loading>
  const topics = activeTopics(catalog.value)
  const items = list.value.items
  const visible = items.filter(item => (!filter || item.pointId === filter)
    && (item.pointName + ' ' + item.stem).toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <>
      <header className="cr-heading">
        <div>
          <h2>课程题库</h2>
          <p>共 {items.length} 题 · 仅本班任课教师和授权助教可维护</p>
        </div>
        <div className="cr-actions">
          <Refresh label="刷新题库" onClick={reload} />
          <button className="btn" disabled={file.busy} onClick={() => file.run(
            () => download(path + '/template', '课程题库模板.xlsx'), () => setNotice('已开始下载题库模板。'))}>
            <Download />下载模板
          </button>
          <button className="btn" disabled={!topics.length} onClick={() => setEditing('import')}><FileSpreadsheet />导入 Excel</button>
          <button className="btn primary" disabled={!topics.length} onClick={() => setEditing('new')}><Plus />新建题目</button>
        </div>
      </header>
      <Problem message={file.error} />
      {notice && <p role="status" className="cr-notice">{notice}</p>}
      {!topics.length && <div className="cr-empty">
        <p>请先添加可用知识点，再创建或导入题目。</p><a className="link" href={courseHref(id, 'catalog')}>前往目录</a>
      </div>}
      {!!items.length && <div className="cr-filter">
        <label className="input-icon"><Search /><input type="search" className="input" value={query}
          placeholder="查找题干或知识点" aria-label="查找题干或知识点" onChange={e => setQuery(e.target.value)} /></label>
        <select className="input" aria-label="按知识点筛选题库" value={filter} onChange={e => setFilter(e.target.value)}>
          <option value="">全部知识点</option>
          {topics.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
        </select>
      </div>}
      {topics.length > 0 && !items.length && <div className="cr-empty"><FileSpreadsheet />
        <p>本班还没有题目。可逐题录入，也可用模板批量导入，核对后统一保存。</p>
      </div>}
      {!!items.length && !visible.length && <p className="muted">没有符合条件的题目。</p>}
      {visible.slice(0, limit).map(item => (
        <details key={item.cardVersion} className="cr-bank-question">
          <summary><span className="tag">{kindLabels[item.kind]}</span><MathText text={item.stem} />
            <small>{item.pointName}{item.active ? '' : ' · 已停用'}</small>
          </summary>
          <QuestionBody question={item} />
          {item.active && <button className="link" onClick={() => setEditing(item)}><Pencil />修订题目</button>}
        </details>
      ))}
      {visible.length > limit && <button className="link cr-more" onClick={() => setLimit(l => l + 25)}>显示更多题目</button>}
      {editing === 'import'
        ? <Workbook path={path} topics={topics} close={close} done={done} denied={reload} />
        : editing && <QuestionForm path={path} topics={topics} old={editing === 'new' ? undefined : editing}
            close={close} done={done} denied={reload} />}
    </>
  )
}

function QuestionBody({ question }: { question: Question }) {
  return <div className="cr-bank-preview">
    {question.options.map(o => <p key={o.label}><b>{o.label}</b> <MathText text={o.text} /></p>)}
    {question.correctAnswer && <p><b>{question.kind === 'OPEN' ? '参考答案' : '正确答案'}</b><MathText text={question.correctAnswer} /></p>}
    {question.explanation && <p><b>解析</b><MathText text={question.explanation} /></p>}
    {question.direction && <p><b>方向提示</b><MathText text={question.direction} /></p>}
  </div>
}

type FormProps = { path: string; close: () => void; done: (message: string) => void; denied: () => void }

function Workbook({ path, topics, close, done, denied }: FormProps & { topics: ReturnType<typeof activeTopics> }) {
  const [selected, setSelected] = useState(topics[0]?.id ?? '')
  const [file, setFile] = useState<File>()
  const [preview, setPreview] = useState<Preview>()
  const [limit, setLimit] = useState(25)
  const { busy, run, error, setError } = useCourseAction(denied)
  function readWorkbook(e: FormEvent) {
    e.preventDefault()
    if (!file?.name.toLowerCase().endsWith('.xlsx') || file.size > 5 * 1024 * 1024 || !file.size) {
      return setError('请选择不超过 5 MiB 的非空 .xlsx 文件。')
    }
    setPreview(undefined)
    const data = new FormData()
    data.set('file', file)
    void run(() => send<Preview>(path + '/preview', data), setPreview)
  }
  function confirm() {
    if (!preview?.valid || !preview.previewId || preview.errors.length || !preview.items.length) return
    void run(() => send<List<BankCard>>(path + '/confirm', { previewId: preview.previewId }),
      result => done('已导入 ' + result.items.length + ' 道题。'))
  }
  return (
    <Modal title="导入 Excel 题库" busy={busy} onClose={close} size="wide">
      <form onSubmit={readWorkbook}>
        <div className="modal-body">
          <label className="field">
            <span>Excel 文件</span>
            <span className="cr-xlsx">
              <input data-initial type="file" aria-label="Excel 文件" accept=".xlsx" disabled={busy}
                onClick={e => { e.currentTarget.value = '' }}
                onChange={e => { setFile(e.target.files?.[0]); setPreview(undefined); setLimit(25); setError('') }} />
              <span className="btn compact">{file ? '更换文件' : '选择文件'}</span>
              <small>{file?.name ?? '请选择 .xlsx 文件'}</small>
            </span>
            <small>使用模板中的“题库”工作表，每批最多 1,000 道题，文件不超过 5 MiB。将示例“进程调度”替换为本班唯一启用的知识点名称，重名时用知识点标识。</small>
          </label>
          <details className="cr-lookup">
            <summary>查询本班知识点标识</summary>
            <select className="input" aria-label="查找知识点" value={selected} onChange={e => setSelected(e.target.value)}>
              {topics.map(t => <option key={t.id} value={t.id}>{t.title}</option>)}
            </select>
            <input className="input" aria-label="知识点标识" value={selected} readOnly onFocus={e => e.target.select()} />
            <small>复制标识，粘贴到“知识点”列。</small>
          </details>
          {preview && (
            <div className="cr-validation">
              {!preview.valid || !!preview.errors.length ? (
                <div role="alert">
                  <strong>整批未导入。请修正后重新选择文件。</strong>
                  <ol>{preview.errors.map((issue, index) => (
                    <li key={index}>{issue.row > 0 && <b>第 {issue.row} 行　</b>}{issue.message}</li>
                  ))}</ol>
                </div>
              ) : (
                <>
                  <p className="cr-notice" role="status">通过校验，共 {preview.items.length} 道题。请核对内容并在 30 分钟内确认。</p>
                  {preview.items.slice(0, limit).map(item => <details key={item.row} className="cr-bank-question">
                    <summary>
                      <span className="tag">第 {item.row} 行 · {kindLabels[item.kind]}</span>
                      <MathText text={item.stem} /><small>{item.pointName}</small>
                    </summary>
                    <QuestionBody question={item} />
                  </details>)}
                  {preview.items.length > limit && <button type="button" className="link cr-more"
                    onClick={() => setLimit(l => l + 25)}>继续核对</button>}
                </>
              )}
            </div>
          )}
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={close}>取消</button>
          <button type="submit" className={preview?.valid ? 'btn' : 'btn primary'} disabled={busy || !file}>
            {preview ? '重新校验' : '校验并预览'}
          </button>
          {preview?.valid && preview.previewId && !preview.errors.length && preview.items.length > 0 &&
            <button type="button" className="btn primary" disabled={busy} onClick={confirm}>确认导入</button>}
        </div>
      </form>
    </Modal>
  )
}

function QuestionForm({ path, topics, old, close, done, denied }: FormProps & {
  topics: ReturnType<typeof activeTopics>; old?: BankCard
}) {
  const [pointId, setPointId] = useState(old?.pointId ?? topics[0]?.id ?? '')
  const [kind, setKind] = useState<CardKind>(old?.kind ?? 'SINGLE')
  const [stem, setStem] = useState(old?.stem ?? '')
  const [answers, setAnswers] = useState(() => ['A', 'B', 'C', 'D'].map(l => old?.options.find(o => o.label === l)?.text ?? ''))
  const [correct, setCorrect] = useState(old?.correctAnswer ?? '')
  const [explanation, setExplanation] = useState(old?.explanation ?? '')
  const [direction, setDirection] = useState(old?.direction ?? '')
  const [preview, setPreview] = useState<Question>()
  const { busy, run, error, setError } = useCourseAction(denied)
  useLeaveGuard(busy || !!stem)
  const options = answers.map((text, i) => ({ label: 'ABCD'[i], text: text.trim() })).filter(o => o.text)
  function submit(e: FormEvent) {
    e.preventDefault()
    if (preview) {
      void run(() => send<BankCard>(old ? path + '/' + key(old.cardVersion) : path, preview, old ? 'PUT' : 'POST'),
        () => done(old ? '已保存新版本，历史作答仍可回查原题。' : '题目已加入课程题库。'))
      return
    }
    if (!pointId || !stem.trim() || (kind !== 'OPEN' && !correct.trim())) return setError('请填写知识点、题干和判分依据。')
    if (kind === 'SINGLE' && (options.length < 2 || options.some(({ label }, i) => label !== 'ABCD'[i])
      || new Set(options.map(o => o.text)).size !== options.length
      || !options.some(o => o.label === correct || o.text === correct))) {
      return setError('请从 A 开始连续填写至少两个不同选项，并选择正确答案。')
    }
    setError('')
    setPreview({ pointId, kind, stem: stem.trim(), options: kind === 'SINGLE' ? options : [],
      correctAnswer: correct.trim() || null, explanation: explanation.trim() || null, direction: direction.trim() || null })
  }
  return (
    <Modal title={old ? '修订题目' : '新建题目'} onClose={close} busy={busy} size="medium">
      <form onSubmit={submit}>
        <div className="modal-body">
          {preview ? <>
            <div className="cr-line"><span className="tag">{kindLabels[kind]}</span>{topics.find(t => t.id === pointId)?.title}</div>
            <h3 className="cr-preview-stem"><MathText text={preview.stem} /></h3>
            <QuestionBody question={preview} />
            {old && <p className="muted">本次保存为新版本，已发布的作业和历史作答保留原题。</p>}
          </> : <fieldset className="form-stack" disabled={busy}>
            <label className="field"><span>知识点</span>
              <select className="input" value={pointId} onChange={e => setPointId(e.target.value)}>
                {topics.map(p => <option key={p.id} value={p.id}>{p.title}</option>)}
              </select>
            </label>
            <label className="field"><span>题型</span>
              <select className="input" value={kind} onChange={e => { setKind(e.target.value as CardKind); setCorrect('') }}>
                {Object.entries(kindLabels).map(([id, label]) => <option value={id} key={id}>{label}</option>)}
              </select>
            </label>
            <label className="field"><span>题干</span>
              <textarea className="input" maxLength={4000} value={stem} onChange={e => setStem(e.target.value)} />
            </label>
            {kind === 'SINGLE' ? <>
              <div className="cr-question-options">
                {answers.map((v, i) => (
                  <label key={i}><b>{'ABCD'[i]}</b>
                    <input aria-label={'选项 ' + 'ABCD'[i]} className="input" placeholder={i > 1 ? '选填' : '填写选项'}
                      maxLength={1000} value={v} onChange={e => setAnswers(answers.map((t, n) => n === i ? e.target.value : t))} />
                  </label>
                ))}
              </div>
              <label className="field"><span>正确答案</span>
                <select className="input" value={options.find(o => [o.label, o.text].includes(correct))?.label ?? ''}
                  onChange={e => setCorrect(e.target.value)}>
                  <option value="">请选择正确选项</option>
                  {options.map(o => <option key={o.label} value={o.label}>{o.label} · {o.text}</option>)}
                </select>
              </label>
            </> : (
              <label className="field"><span>{kind === 'SHORT' ? '标准答案' : '参考答案（选填）'}</span>
                <textarea className="input" maxLength={4000} value={correct} onChange={e => setCorrect(e.target.value)} />
              </label>
            )}
            <label className="field"><span>解析 <small>选填</small></span>
              <textarea className="input" aria-label="解析" value={explanation} maxLength={4000} onChange={e => setExplanation(e.target.value)} />
            </label>
            <label className="field"><span>方向提示 <small>选填</small></span>
              <textarea className="input" aria-label="方向提示" value={direction} maxLength={1000} onChange={e => setDirection(e.target.value)} />
              <small>只提供思路，不要在提示中写出答案或完整解法。</small>
            </label>
          </fieldset>}
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={preview ? () => { setPreview(undefined); setError('') } : close}>
            {preview ? '继续编辑' : '取消'}
          </button>
          <button className="btn primary" disabled={busy}>{preview ? '确认保存' : '预览题目'}</button>
        </div>
      </form>
    </Modal>
  )
}
