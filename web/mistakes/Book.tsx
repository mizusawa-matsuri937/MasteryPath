import { useState } from 'react'
import { BookOpen, ChevronRight, Image, LockKeyhole, Plus, Search } from 'lucide-react'
import { Refresh } from '../src/classroom/common'
import { useResource } from '../src/components/hooks'
import { Loading, Modal, Problem } from '../src/components/ui'
import { courseHref, type Course } from '../src/courses/model'
import type { List } from '../src/model'
import { MathText } from '../src/study/MathText'
import { formatTime } from '../src/study/types'
import { causes, entry, originNames, shelf, type Mistake } from './model'

export function Book({ courses, course }: { courses: Course[]; course?: Course }) {
  const [point, setPoint] = useState('')
  const [cause, setCause] = useState('')
  const [term, setTerm] = useState('')
  const [limit, setLimit] = useState(25)
  const [choose, setChoose] = useState(false)
  const path = '/mistakes' + (course ? '?' + new URLSearchParams({ scopeId: course.id }) : '')
  const { value, error, loading, reload } = useResource<List<Mistake>>(path)
  const items = (value?.items ?? []).filter(item => course ? item.scopeId === course.id :
    courses.some(c => c.id === item.scopeId))
  const points = new Map(items.map(item =>
    [item.pointId, (course ? '' : item.scopeName + ' · ') + item.pointName]))
  const keyword = term.trim().toLocaleLowerCase()
  const visible = items.filter(item => (!point || point === item.pointId) &&
    (!cause || cause === (item.cause ?? 'NONE')) &&
    (!keyword || [item.stem, item.answer, item.pointName].some(s => s.toLocaleLowerCase().includes(keyword))))
  const target = course ?? (courses.length === 1 ? courses[0] : undefined)
  const filtered = !!(point || cause || term)
  function clear() {
    setPoint('')
    setTerm('')
    setCause('')
    setLimit(25)
  }

  return <>
    <div className="page-heading">
      <div>
        <h1>错题本</h1>
        <p>{course ? course.name + ' · ' + course.term : '汇集你在各门课程中确认过的错题'}</p>
      </div>
      {target ? <a className="btn primary" href={entry(target.id, 'new')}><Plus />录入错题</a> :
        <button type="button" className="btn primary" onClick={() => setChoose(true)}><Plus />录入错题</button>}
    </div>
    <div className="mk-filter" role="search" aria-label="筛选错题">
      <label className="input-icon"><Search />
        <input className="input" type="search" aria-label="搜索错题" placeholder="搜索题干、作答或知识点"
          value={term} onChange={e => { setTerm(e.target.value); setLimit(25) }} />
      </label>
      <select className="input" value={course?.id ?? ''} aria-label="筛选课程"
        onChange={event => { location.hash = shelf(event.target.value) }}>
        <option value="">全部课程</option>
        {courses.map(c => <option key={c.id} value={c.id}>{c.name} · {c.term}</option>)}
      </select>
      <select className="input" value={point} aria-label="筛选知识点" onChange={e => { setPoint(e.target.value); setLimit(25) }}>
        <option value="">全部知识点</option>
        {Array.from(points, ([id, name]) => <option value={id} key={id}>{name}</option>)}
      </select>
      <select className="input" value={cause} aria-label="筛选错因" onChange={e => { setCause(e.target.value); setLimit(25) }}>
        <option value="">全部错因</option>
        {causes.map(name => <option value={name} key={name}>{name}</option>)}
        <option value="NONE">暂未归类</option>
      </select>
    </div>
    <div className="mk-split mk-count">
      <span role="status">{value && (filtered ? '筛选出 ' + visible.length + ' / ' + items.length + ' 题' :
        '共 ' + items.length + ' 题')}</span>
      <div className="mk-actions">
        {filtered && <button className="link" onClick={clear}>清空筛选</button>}
        {course && <a className="link" href={courseHref(course.id)}>课程目录</a>}
        <Refresh label="刷新错题本" onClick={reload} />
      </div>
    </div>
    <Problem message={error} retry={reload} />
    {loading && <Loading>正在读取错题…</Loading>}
    {value && !visible.length && <div className="mk-empty">
      <BookOpen aria-hidden />
      <h2>{filtered ? '没有符合条件的错题' : '还没有收录错题'}</h2>
      <p>{filtered ? '请换个关键词，或清空筛选。' : '可以手动录入、拍照校对，或从课程中的提问与作答带入。'}</p>
    </div>}
    <ul className="mk-list">{visible.slice(0, limit).map(item =>
      <li key={item.mistakeId}>
        <a href={entry(item.scopeId, item.mistakeId)}>
          <div className="mk-row-body">
            <div className="mk-meta">
              <span>{!course && item.scopeName + ' · '}{item.pointName}</span>
              <span className="tag">{item.cause ?? '暂未归类'}</span>
              {item.restricted && <span className="mk-lock"><LockKeyhole />解析受限</span>}
            </div>
            <MathText text={item.stem} />
            <small>{item.imageId && <Image aria-hidden />}{originNames[item.source]} · {formatTime(item.updatedAt)}</small>
          </div>
          <div className="mk-round"><strong>第 {item.round} 轮</strong><small>会了 {item.understoodCount} 次</small></div>
          <ChevronRight aria-hidden />
        </a>
      </li>)}</ul>
    {visible.length > limit && <button className="link mk-more" onClick={() => setLimit(n => n + 25)}>显示更多错题</button>}
    {choose && <Modal title="选择录入课程" onClose={() => setChoose(false)}>
      <div className="modal-body mk-options">{courses.map(course =>
        <a key={course.id} className="mk-split" href={entry(course.id, 'new')}>
          <span>{course.name} · {course.term}</span><ChevronRight aria-hidden />
        </a>)}</div>
    </Modal>}
  </>
}
