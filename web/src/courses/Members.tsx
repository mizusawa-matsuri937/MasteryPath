import { useEffect, useRef, useState, type FormEvent } from 'react'
import { Check, Copy, RefreshCw, ShieldCheck, UserPlus, UsersRound } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { IconButton, Loading, Modal, Problem } from '../components/ui'
import type { List } from '../model'
import { formatTime } from '../study/types'
import { useWorkspace } from '../workspace'
import { coursePath, inviteUrl, localTime, roles, type Course, type Member } from './model'

export function Members({ course, update }: { course: Course; update: (course: Course) => void }) {
  const { notify } = useWorkspace()
  const list = useResource<List<Member>>(coursePath(course.id) + '/members')
  const rendered = useRef<List<Member> | undefined>(undefined)
  useEffect(() => {
    if (!list.value) return
    const studentCount = list.value.items.filter(item => item.role === 'STUDENT').length
    // A manual refresh or role change returns a newer roster than the page
    // header. A newer membership poll, conversely, invalidates an old roster.
    if (rendered.current !== list.value) {
      rendered.current = list.value
      if (course.studentCount !== studentCount) update({ ...course, studentCount })
    } else if (course.studentCount !== studentCount) list.reload()
  }, [list.value, list.reload, course, update])
  const [reset, setReset] = useState(false)
  const [change, setChange] = useState<{ grant: boolean; username: string }>()
  const [query, setQuery] = useState('')
  const code = course.inviteCode
  const items = list.value?.items || []
  const match = items.filter(m => [m.displayName, m.username, roles[m.role]].some(value =>
    value.toLocaleLowerCase().includes(query.trim().toLocaleLowerCase())))
  async function copy() {
    if (!code) return
    try { await navigator.clipboard.writeText(code); notify('已复制邀请码') }
    catch { notify('请选中页面上的邀请码复制', 'info') }
  }
  return (
    <section className="course-members">
      <section className="invite-panel">
        {code && <div className="qr-paper">
          <QRCodeSVG value={inviteUrl(code)} level="M" marginSize={4} title="课程邀请二维码" role="img" aria-label="课程邀请二维码" />
        </div>}
        <div className="invite-detail">
          <h2>邀请学生</h2>
          <div className="invite-number"><strong className="code-text">{code}</strong>
            <IconButton label="复制邀请码" disabled={!code} onClick={copy}><Copy /></IconButton>
          </div>
          <p>{course.inviteExpiresAt ? '有效至 ' + formatTime(course.inviteExpiresAt) + '（北京）' : '未设置有效期限'}</p>
          <button className="link" onClick={() => setReset(true)}>重置邀请码</button>
        </div>
        <div className="invite-instructions">
          <h3>学生如何加入？</h3>
          <p>在“我的课程”选择“加入课程”，扫描左侧二维码或输入邀请码。核对课程后确认加入。</p>
        </div>
      </section>
      <header className="section-heading">
        <h2>班级成员 <small>{list.value && items.length}</small></h2>
        <div className="tools">
          <IconButton label="刷新成员" disabled={list.loading} onClick={list.reload}><RefreshCw /></IconButton>
          <button className="btn compact" onClick={() => setChange({ grant: true, username: '' })}><UserPlus />授权助教</button>
        </div>
      </header>
      <label className="input-icon">
        <UsersRound />
        <input type="search" className="input" value={query} onChange={event => setQuery(event.target.value)}
          placeholder="查找成员、账号或角色" aria-label="查找班级成员" />
      </label>
      <Problem message={list.error} retry={list.reload} />
      {list.loading && <Loading />}
      {list.value && !match.length && <p className="muted">没有匹配的成员。</p>}
      <ol className="member-rows">{match.map(member => (
        <li key={member.accountId}>
          <span className="avatar">{Array.from(member.displayName)[0]}</span>
          <div><h3>{member.displayName}</h3><p className="muted">{member.username}</p></div>
          <span>{roles[member.role]}</span>
          <small>{formatTime(member.joinedAt)} 加入</small>
          <div className="member-action">
            {member.role !== 'TEACHER' && <button className="link" type="button"
              onClick={() => setChange({ username: member.username, grant: member.role === 'STUDENT' })}>
              {member.role === 'ASSISTANT' ? '撤销授权' : '设为助教'}
            </button>}
          </div>
        </li>
      ))}</ol>
      {reset && <ResetInvite course={course} close={() => setReset(false)} update={value => {
        update(value)
        setReset(false)
        notify('邀请码已更新，旧码已失效')
      }} />}
      {change && <ChangeAssistant course={course} {...change} close={() => setChange(undefined)} saved={() => {
        list.reload()
        notify(change.grant ? '已授权本班目录与题库维护' : '已撤销本班助教权限')
        setChange(undefined)
      }} />}
    </section>
  )
}

function ResetInvite({ course, update, close }: { course: Course; update: (value: Course) => void; close: () => void }) {
  const [expires, setExpires] = useState('')
  const { error, busy, run } = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    void run(async () => update(await send<Course>(coursePath(course.id) + '/invite', { inviteExpiresAt: localTime(expires) })))
  }
  return (
    <Modal title="重置邀请码？" onClose={close} busy={busy}>
      <form onSubmit={submit}>
        <fieldset className="modal-body form-stack" disabled={busy}>
          <p className="explain">“{course.name}”将生成新的邀请码和二维码，旧码立即失效，不影响已入班成员。</p>
          <label className="field"><span>新邀请码有效期（北京）</span>
            <input type="datetime-local" data-initial className="input" aria-label="新邀请码有效期"
              value={expires} onChange={event => setExpires(event.target.value)} />
            <small>留空则不设期限。</small>
          </label>
          <Problem message={error} />
        </fieldset>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={close}>取消</button>
          <button className="btn primary" type="submit" disabled={busy}><RefreshCw />确认重置</button>
        </div>
      </form>
    </Modal>
  )
}

function ChangeAssistant({ course, username, grant, saved, close }: {
  course: Course; username: string; grant: boolean; saved: () => void; close: () => void
}) {
  const [who, setWho] = useState(username)
  const { busy, run, error, setError } = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!who.trim()) return setError('请填写对方的登录账号。')
    void run(async () => {
      await send(coursePath(course.id) + '/assistants', { username: who.trim(), grant })
      saved()
    })
  }
  return (
    <Modal title={grant ? '授权助教' : '撤销助教权限？'} busy={busy} onClose={close}>
      <form onSubmit={submit}>
        <fieldset className="modal-body form-stack" disabled={busy}>
          <div className="course-context"><ShieldCheck />{course.name} · {course.term}</div>
          <label className="field"><span>助教账号</span>
            <input className="input" maxLength={40} data-initial readOnly={!!username}
              value={who} onChange={e => setWho(e.target.value)} placeholder="请输入已注册的账号" />
          </label>
          <p className="explain">{grant
            ? '授权后仅可维护本班目录和题库。助教无权管理资料、发布或延期作业、查看班级报告。'
            : '撤销后将失去本班的目录与题库维护权。原为学生的成员恢复学生身份，否则移出本班。'}</p>
          <Problem message={error} />
        </fieldset>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={close}>取消</button>
          <button className={'btn ' + (grant ? 'primary' : 'danger')} type="submit" disabled={busy}><Check />{grant ? '确认授权' : '确认撤销'}</button>
        </div>
      </form>
    </Modal>
  )
}
