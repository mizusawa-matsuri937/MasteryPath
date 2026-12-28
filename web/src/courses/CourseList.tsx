import { useEffect, useRef, useState, type FormEvent } from 'react'
import { ArrowRight, BookOpen, Check, ChevronRight, GraduationCap, Plus, RefreshCw, ScanLine, UsersRound } from 'lucide-react'
import { send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { IconButton, Loading, Modal, Problem } from '../components/ui'
import { useAccount } from '../identity/session'
import type { List } from '../model'
import { courseHref, inviteNumber, localTime, roles, type Course, type Preview } from './model'
import { Scan } from './Scan'

export function CourseSelector({ courses, id, onChange, label = '切换课程' }: {
  courses: Course[]; id: string; onChange: (id: string) => void; label?: string
}) {
  return (
    <select className="input course-selector" aria-label={label} value={id}
      onChange={event => onChange(event.target.value)}>
      {courses.map(item => <option key={item.id} value={item.id}>
        {item.name} · {item.term} · {roles[item.role]}
      </option>)}
    </select>
  )
}

export function CourseList({ join = false, code }: { join?: boolean; code?: string }) {
  const { me, refresh } = useAccount()
  const list = useResource<List<Course>>('/courses')
  const [dialog, setDialog] = useState<'join' | 'create' | null>(join ? 'join' : null)
  const member = me.qualification === 'APPROVED'
  const action = useAction()
  const items = list.value?.items || []
  function close() {
    if (join) location.hash = '#/courses'
    setDialog(null)
  }
  return (
    <div className="content course-list">
      <div className="page-heading">
        <div>
          <h1>我的课程</h1>
          <p>{member ? '在任教的班级管理目录、题库和作业。' : '用老师提供的课程邀请码加入教学班。'}</p>
        </div>
        <div className="tools">
          <IconButton label="刷新课程" disabled={list.loading || action.busy} onClick={() => {
            list.reload()
            void action.run(async () => { await refresh() })
          }}><RefreshCw /></IconButton>
          <button className={'btn' + (member ? '' : ' primary')} onClick={() => setDialog('join')}><ScanLine />加入课程</button>
          {member && <button className="btn primary" onClick={() => setDialog('create')}><Plus />创建教学班</button>}
        </div>
      </div>
      <Problem message={list.error || action.error} retry={list.reload} />
      {list.loading ? <Loading /> : list.value && (!items.length
        ? <section className="empty-course">
          <span className="symbol"><BookOpen /></span>
          <h2>还没有加入课程</h2>
          <p>{member ? '你可以创建教学班，也可以用邀请码加入其他课程。' : '扫码或输入 6 位邀请码，核对课程名称和学期后确认。'}</p>
          <button className="link" onClick={() => setDialog('join')}>输入邀请码<ArrowRight /></button>
        </section>
        : <section><h2>全部教学班 <small>{items.length}</small></h2>
          <ul className="course-rows">{items.map(item => (
            <li key={item.id}>
              <a href={courseHref(item.id)} className="course-row">
                <span className="symbol">{item.role === 'TEACHER' ? <GraduationCap /> : <BookOpen />}</span>
                <div><h3>{item.name}</h3><p>{item.term} · {item.teacherName}</p></div>
                <span className="class-size"><UsersRound />{item.studentCount} 名学生</span>
                <span className={'tag ' + (item.role === 'STUDENT' ? '' : 'green')}>{roles[item.role]}</span>
                <ChevronRight />
              </a>
            </li>
          ))}</ul>
        </section>)}
      {!member && <aside className="teaching-prompt">
        <GraduationCap /><div>
          <h3>{me.qualification === 'PENDING' ? '教师资格审核中' : '想创建自己的教学班？'}</h3>
          <p>{me.qualification === 'PENDING' ? '等待期间仍可加入其他课程。' : '通过教师资格审核后，即可建班、邀请学生和发布作业。'}</p>
        </div>
        <a className="link" href="#/account/teacher">
          {me.qualification === 'NONE' ? '申请教师资格' : '查看审核进度'}<ChevronRight />
        </a>
      </aside>}
      {dialog === 'join' && <JoinDialog initial={code} onClose={close} />}
      {dialog === 'create' && member && <CreateDialog onClose={close} />}
    </div>
  )
}

function JoinDialog({ initial, onClose }: { initial?: string; onClose: () => void }) {
  const [code, setCode] = useState(initial ? inviteNumber(initial) : '')
  const [preview, setPreview] = useState<Preview>()
  const { busy, run, setError, error } = useAction()
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!/^[0-9]{6}$/.test(code)) return setError('请填写老师提供的 6 位数字邀请码。')
    void run(async () => {
      if (!preview) {
        const data = await send<Preview>('/courses/preview', { code })
        if (alive.current) setPreview(data)
      } else {
        const data = await send<Course>('/courses/join', { code, courseId: preview.id })
        if (alive.current) location.hash = courseHref(data.id)
      }
    })
  }
  return (
    <Modal title={preview ? '确认课程信息' : '加入课程'} onClose={onClose} busy={busy}>
      <form onSubmit={submit}>
        <fieldset disabled={busy} className="modal-body form-stack">
          {preview ? <div className="class-preview">
            <span className="symbol"><BookOpen /></span><h3>{preview.name}</h3>
            <p>{preview.term}</p><p>任课教师　{preview.teacherName}</p>
            {preview.joined && <span className="tag green">已加入本班</span>}
          </div> : <>
            <label className="field"><span>6 位邀请码</span>
              <input className="input code-input" type="text" inputMode="numeric" data-initial maxLength={6}
                aria-label="邀请码" autoComplete="off" value={code} onChange={e => { setCode(e.target.value.trim()); setError('') }} placeholder="000000" />
            </label>
            {!busy && <Scan onFound={value => { setCode(value); setError('') }} />}
          </>}
          <Problem message={error} />
        </fieldset>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy}
            onClick={() => { if (!preview) return onClose(); setError(''); setPreview(undefined) }}>{preview ? '重新输入' : '取消'}</button>
          <button className="btn primary" type="submit" disabled={busy}>
            {busy ? '正在核对…' : preview ? preview.joined ? '进入课程' : '确认加入' : '预览课程'}<ArrowRight />
          </button>
        </div>
      </form>
    </Modal>
  )
}

function CreateDialog({ onClose }: { onClose: () => void }) {
  const [name, setName] = useState('')
  const [term, setTerm] = useState('')
  const [expires, setExpires] = useState('')
  const { busy, run, setError, error } = useAction()
  const alive = useRef(true)
  useEffect(() => () => { alive.current = false }, [])
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!name.trim() || !term.trim()) return setError('请填写课程名称和学期。')
    void run(async () => {
      const result = await send<Course>('/courses', { name: name.trim(), term: term.trim(), inviteExpiresAt: localTime(expires) })
      if (alive.current) location.hash = courseHref(result.id, 'members')
    })
  }
  return (
    <Modal title="创建教学班" onClose={onClose} busy={busy}>
      <form onSubmit={submit}>
        <fieldset className="modal-body form-stack" disabled={busy}>
          <label className="field"><span>课程名称</span>
            <input className="input" data-initial maxLength={120} value={name} onChange={e => setName(e.target.value)} placeholder="例如，操作系统" />
          </label>
          <label className="field"><span>学期</span>
            <input className="input" maxLength={120} value={term} onChange={e => setTerm(e.target.value)} placeholder="例如，2026–2027 学年秋季" />
          </label>
          <label className="field"><span>邀请码有效期（北京）<small>选填</small></span>
            <input className="input" type="datetime-local" aria-label="邀请码有效期" value={expires} onChange={e => setExpires(e.target.value)} />
            <small>留空则不设期限。建班后可随时重置邀请码。</small>
          </label>
          <Problem message={error} />
        </fieldset>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" disabled={busy}><Check />{busy ? '正在创建…' : '确认建班'}</button>
        </div>
      </form>
    </Modal>
  )
}
