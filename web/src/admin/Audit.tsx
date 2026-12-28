import { useState, type FormEvent } from 'react'
import { ChevronDown } from 'lucide-react'
import { useResource } from '../components/hooks'
import { Problem } from '../components/ui'
import type { List } from '../model'
import { qualifications, Records } from './common'
import { labels } from './parameters'

const actions: Record<string, string> = {
  TEACHER_APPLIED: '申请教师资格', TEACHER_REVIEWED: '审核教师资格',
  ACCOUNT_CREATED: '创建账号', ACCOUNT_STATUS: '变更账号状态', PASSWORD_RESET: '重置密码',
  SPACE_CLAIMED: '关联个人空间', SETTINGS_CHANGED: '变更系统参数',
  COURSE_CREATED: '建立教学班', COURSE_JOINED: '加入教学班', COURSE_LEFT: '退出教学班',
  ASSISTANT_CHANGED: '调整助教权限',
  INVITE_RESET: '重置邀请码', CATALOG_SAVE: '保存课程目录', BANK_ADD: '新增题目',
  BANK_REVISE: '修订题目', BANK_IMPORT: '导入题库', ASSIGNMENT_PUBLISHED: '发布作业',
  ASSIGNMENT_EXTENDED: '延长作业期限', WECHAT_BOUND: '关联微信', WECHAT_SUBSCRIBED: '订阅微信摘要',
  WECHAT_UNSUBSCRIBED: '取消微信摘要', WECHAT_DECLINED: '未授权微信摘要',
}
const fields: Record<string, string> = {
  ...labels, isAdmin: '管理员', disabled: '账号状态', qualification: '教师资格', name: '课程名称',
  term: '学期', courseId: '教学班', role: '课程身份', expiresAt: '失效时间', startsAt: '开始时间', deadline: '截止时间',
  hintMode: '提示模式', cardCount: '题目数', revision: '修订号', count: '题目数',
}
const roles: Record<string, string> = {
  ...qualifications, STUDENT: '学生', ASSISTANT: '助教', TEACHER: '任课教师',
}
const timestamp = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', year: 'numeric', month: '2-digit', day: '2-digit',
  hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})

type Snapshot = Record<string, unknown> | null
type AuditItem = {
  id: string; action: string; actorId: string; actorName: string; target: string
  createdAt: string; reason: string | null; before: Snapshot; after: Snapshot
}

function show(name: string, value: unknown) {
  if (value == null) return '—'
  if (name === 'disabled') return value ? '已禁用' : '已启用'
  if (name === 'hintMode') return value ? '开启' : '关闭'
  if (typeof value === 'boolean') return value ? '是' : '否'
  if (typeof value === 'number') return String(value)
  if (typeof value !== 'string') return '—'
  if (name === 'role' || name === 'qualification') return Object.hasOwn(roles, value) ? roles[value] : '—'
  if (['startsAt', 'deadline', 'expiresAt'].includes(name)) return timestamp.format(new Date(value))
  return value
}

function Entry({ item }: { item: AuditItem }) {
  // Only present known business fields, even if a future API adds private metadata.
  const title = Object.hasOwn(actions, item.action) ? actions[item.action] : '其他操作'
  const columns = Object.keys(fields).filter(name => name in (item.before || {}) || name in (item.after || {}))
  return <article className="admin-audit-entry">
    <div className="admin-line">
      <h3>{title}</h3>
      <small><time dateTime={item.createdAt}>{timestamp.format(new Date(item.createdAt))}</time></small>
    </div>
    <div className="admin-subjects">
      <span>操作人　<b>{item.actorName || item.actorId}</b>
        {item.actorName && <small className="admin-id">{item.actorId}</small>}
      </span>
      <span>对象　<b>{item.target}</b></span>
    </div>
    {item.reason && <p>依据　{item.reason}</p>}
    {!!columns.length && <details>
      <summary><ChevronDown />查看变更前后</summary>
      <table className="admin-changes" aria-label={title + '前后对照'}>
        <thead><tr><th>项目</th><th>变更前</th><th>变更后</th></tr></thead>
        <tbody>{columns.map(name => <tr key={name}>
          <th scope="row">{fields[name]}</th>
          <td>{show(name, item.before?.[name])}</td>
          <td>{show(name, item.after?.[name])}</td>
        </tr>)}</tbody>
      </table>
    </details>}
  </article>
}

export function Audit() {
  const [start, setStart] = useState('')
  const [end, setEnd] = useState('')
  const [action, setAction] = useState('')
  const [error, setError] = useState('')
  const [query, setQuery] = useState('')
  const list = useResource<List<AuditItem>>('/admin/audit' + query)
  function search(e: FormEvent) {
    e.preventDefault()
    if (start && end && start >= end) return setError('结束时间必须晚于起始时间。')
    setError('')
    const params = new URLSearchParams()
    if (start) params.set('start', start + ':00+08:00')
    if (end) params.set('end', end + ':00+08:00')
    if (action) params.set('action', action)
    const next = params.toString() ? '?' + params.toString() : ''
    if (next === query) list.reload()
    setQuery(next)
  }
  function reset() {
    setStart('')
    setEnd('')
    setAction('')
    setError('')
    setQuery('')
    if (!query) list.reload()
  }
  return <>
    <form className="admin-audit-search" onSubmit={search}>
      <label className="field"><span>操作类型</span>
        <select className="input" aria-label="操作类型" value={action} onChange={e => setAction(e.target.value)}>
          <option value="">全部操作</option>
          {Object.entries(actions).map(([code, name]) => <option key={code} value={code}>{name}</option>)}
        </select>
      </label>
      <label className="field"><span>起始时间（含）</span>
        <input type="datetime-local" className="input" value={start} onChange={e => setStart(e.target.value)} />
      </label>
      <label className="field"><span>结束时间（不含）</span>
        <input type="datetime-local" className="input" value={end} onChange={e => setEnd(e.target.value)} />
      </label>
      <div className="tools">
        <button className="btn primary" type="submit">查询</button>
        <button className="btn" type="button" onClick={reset}>重置</button>
      </div>
    </form>
    <Problem message={error} />
    <Records key={query} resource={list} empty="此范围内暂无审计记录">
      {item => <Entry item={item} />}
    </Records>
  </>
}
