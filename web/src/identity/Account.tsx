import { useState, type FormEvent } from 'react'
import {
  ArrowRight, Bell, BookOpen, Check, ChevronRight, Download, Eye, EyeOff,
  FileCheck2, FileUp, GraduationCap, Link2, LogOut, QrCode, RefreshCw, Smartphone, UserRound,
} from 'lucide-react'
import { download, key, send } from '../api'
import { useAction } from '../components/hooks'
import { Confirm, Modal, Problem } from '../components/ui'
import { formatTime } from '../study/types'
import { useWorkspace } from '../workspace'
import { qualifications, useAccount, type Identity, type TeacherApplication } from './session'
import { WechatDialog, WechatPage } from './Wechat'
import './account.css'

export function SignIn({ initial = 'login', returnTo = '#/' }: { initial?: string; returnTo?: string }) {
  const { changed } = useAccount()
  const [register, setRegister] = useState(initial === 'register')
  const [scanning, setScanning] = useState(false)
  const [username, setUsername] = useState('')
  const [displayName, setDisplayName] = useState('')
  const [password, setPassword] = useState('')
  const [visible, setVisible] = useState(false)
  const { error, busy, run, setError } = useAction()
  function switchMode(value: boolean) {
    setRegister(value)
    setPassword('')
    setError('')
    setVisible(false)
  }
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!username.trim() || !password.trim() || register && !displayName.trim()) return setError('请先填写完整信息。')
    if (register && (username.trim().length < 3 || password.length < 8)) return setError('账号至少 3 个字符，密码至少 8 个字符。')
    void run(async () => {
      const next = await send<Identity>(register ? '/auth/register' : '/auth/login', {
        username: username.trim(), password, ...(register ? { displayName: displayName.trim() } : {}),
      })
      setPassword('')
      changed(next.canClaim || next.claimConflict ? '#/account' : returnTo)
    })
  }
  return (
    <section className="account-entry content">
      <div className="auth-intro">
        <div className="auth-mark"><BookOpen />MasteryPath</div>
        <h1>{register ? '创建个人账号' : '登录学习空间'}</h1>
        <p>{returnTo.startsWith('#/courses') ? '登录后可通过邀请码或扫码加入班级。'
          : '在不同设备上沿用同一份学习记录，也可以加入老师的课程。'}</p>
        <p>当前浏览器的个人资料仅在你确认关联后才会转入账号。</p>
        <a className="link" href="#/">继续使用访客空间<ArrowRight /></a>
      </div>
      <form className="auth-form" onSubmit={submit}>
        <fieldset disabled={busy}>
          <nav className="account-tabs" aria-label="登录方式">
            <button type="button" aria-pressed={!register} onClick={() => switchMode(false)}>登录</button>
            <button type="button" aria-pressed={register} onClick={() => switchMode(true)}>注册</button>
          </nav>
          <label className="field"><span>账号</span>
            <input className="input" aria-label="账号" autoComplete="username" autoCapitalize="none" spellCheck={false} maxLength={40}
              value={username} onChange={e => setUsername(e.target.value)} placeholder="输入账号" />
            {register && <small>3～40 个字符，可用汉字、字母、数字和 _ . - @</small>}
          </label>
          {register && <label className="field"><span>显示名称</span>
            <input className="input" maxLength={60} autoComplete="nickname" value={displayName}
              onChange={e => setDisplayName(e.target.value)} placeholder="课堂中显示的名字" />
          </label>}
          <label className="field"><span>密码</span>
            <span className="password-box">
              <input className="input" aria-label="密码" type={visible ? 'text' : 'password'} maxLength={128}
                autoComplete={register ? 'new-password' : 'current-password'} value={password}
                onChange={e => setPassword(e.target.value)} placeholder={register ? '8～128 个字符' : '输入密码'} />
              <button className="icon-btn" type="button" aria-label={visible ? '隐藏密码' : '显示密码'} onClick={() => setVisible(!visible)}>
                {visible ? <EyeOff /> : <Eye />}
              </button>
            </span>
          </label>
          <Problem message={error} />
          <button className="btn primary" type="submit">{busy ? '正在验证…' : register ? '创建账号' : '登录账号'}<ArrowRight /></button>
          {register ? <p className="muted">注册后可加入课程。建班前需申请教师资格。</p>
            : <button className="btn wechat-login" type="button" onClick={() => {
              setVisible(false)
              setPassword('')
              setError('')
              setScanning(true)
            }}><QrCode />微信扫码登录</button>}
        </fieldset>
      </form>
      {scanning && <WechatDialog purpose="LOGIN" returnTo={returnTo} onClose={() => setScanning(false)} />}
    </section>
  )
}

export function AccountPage({ tab }: { tab: string }) {
  const { me, changed, messages } = useAccount()
  const [confirm, setConfirm] = useState<'claim' | 'logout'>()
  const { busy, error, run, setError } = useAction()
  const user = me.account
  if (!user) return <SignIn key={tab} initial={tab} />
  const page = tab === 'teacher' || tab === 'notifications' || tab === 'wechat' ? tab : 'profile'
  const hasUnread = messages.some(item => !item.readAt)
  function open(action: 'claim' | 'logout') { setError(''); setConfirm(action) }
  return (
    <section className="content account-page">
      <header className="page-heading">
        <div><h1>我的账号</h1><p>管理个人空间、教师资格和通知。</p></div>
        <button className="btn compact" onClick={() => open('logout')}><LogOut />退出登录</button>
      </header>
      <nav aria-label="账号管理" className="account-tabs">
        <a href="#/account" aria-current={page === 'profile' ? 'page' : undefined}>账号信息</a>
        <a href="#/account/teacher" aria-current={page === 'teacher' ? 'page' : undefined}>教师资格</a>
        <a href="#/account/wechat" aria-current={page === 'wechat' ? 'page' : undefined}>微信提醒</a>
        <a href="#/account/notifications" aria-current={page === 'notifications' ? 'page' : undefined}>通知{hasUnread && <i className="notify-dot" />}</a>
      </nav>
      {page === 'teacher' ? <TeacherQualification /> : page === 'notifications' ? <Notifications /> : page === 'wechat' ? <WechatPage /> :
        <div className="identity-body">
          <div className="identity-person">
            <span className="avatar"><UserRound /></span>
            <div><h2>{user.displayName}</h2><p className="muted">{user.username}</p></div>
            {user.isAdmin && <span className="tag green">系统管理员</span>}
          </div>
          {me.canClaim && <section className="account-note">
            <Link2 /><div><h3>关联这个浏览器的访客空间</h3>
              <p>将访客空间的路径、资料、问答、进度与复习记录归入当前账号。请先确认这些记录属于你。</p>
              <button className="btn primary compact" onClick={() => open('claim')}>关联个人空间</button>
            </div>
          </section>}
          {me.claimConflict && <div className="account-note"><Link2 /><div><h3>两个空间都有记录</h3>
            <p>已保留两边的独立内容。退出登录后可返回原访客空间。</p></div></div>}
          <a className="account-item" href="#/account/teacher">
            <GraduationCap /><span>教师资格<small>通过审核后可以创建教学班</small></span>
            <span className="tag">{qualifications[me.qualification]}</span><ChevronRight />
          </a>
          <a className="account-item" href="#/courses"><BookOpen /><span>我的课程<small>进入教学班或通过邀请码加入</small></span><ChevronRight /></a>
          <a className="account-item" href="#/account/wechat"><Smartphone /><span>微信与复习摘要<small>关联微信，查看授权次数或取消订阅</small></span><ChevronRight /></a>
          <a className="account-item" href="#/account/notifications"><Bell /><span>账号通知<small>查看资格审核和账号变更消息</small></span><ChevronRight /></a>
        </div>}
      {confirm && <Confirm title={confirm === 'claim' ? '确认关联个人空间？' : '确认退出登录？'}
        submit={confirm === 'claim' ? '确认关联' : '确认退出'} danger={false}
        busy={busy} error={error} onClose={() => setConfirm(undefined)} onConfirm={() => run(async () => {
          if (confirm === 'claim') await send('/auth/claim', { confirm: true })
          else await send('/auth/logout')
          changed('#/')
        })}>
        {confirm === 'claim' ? '关联后，访客记录将随账号“' + user.username + '”保存，原访客入口将无法再访问这些内容。'
          : '当前浏览器中这个账号的所有标签页都会退出。未保存的输入将丢失。'}
      </Confirm>}
    </section>
  )
}

function TeacherQualification() {
  const { me, refresh, setApplication } = useAccount()
  const { notify } = useWorkspace()
  const [show, setShow] = useState(false)
  const { error, run, busy } = useAction()
  const app = me.application
  const status = me.qualification
  return (
    <div className="identity-body">
      <header className="section-heading">
        <h2>教师资格 <span className={'tag ' + (status === 'APPROVED' ? 'green' : status === 'NONE' ? '' : 'orange')}>{qualifications[status]}</span></h2>
        <button type="button" className="link" disabled={busy} onClick={() => run(async () => { await refresh() })}><RefreshCw />刷新进度</button>
      </header>
      <p className="muted">{status === 'APPROVED' ? '你已获得建班资格。授课权限按每个教学班单独管理。'
        : status === 'PENDING' ? '管理员正在审核，在此期间可以继续使用学生功能。'
          : status === 'REJECTED' ? '请根据驳回原因补充材料，再提交审核。' : '申请时需要提交工作证明和简短说明。证明仅本人和管理员可查阅。'}</p>
      {app && <dl className="application-info">
        <dt>提交时间</dt><dd>{formatTime(app.submittedAt)}</dd>
        <dt>申请说明</dt><dd>{app.statement}</dd>
        <dt>证明文件</dt><dd><button type="button" className="link account-file" disabled={busy}
          onClick={() => run(() => download('/teacher-applications/' + key(app.id) + '/proof', app.proofName))}>
          <Download />{app.proofName}
        </button></dd>
        {app.decidedAt && <><dt>处理时间</dt><dd>{formatTime(app.decidedAt)}</dd></>}
        {app.reason && <><dt>{status === 'REJECTED' ? '驳回原因' : '审核依据'}</dt><dd>{app.reason}</dd></>}
      </dl>}
      <Problem message={error} />
      {status === 'APPROVED' ? <a className="btn primary" href="#/courses">进入我的课程<ArrowRight /></a>
        : status !== 'PENDING' && <button className="btn primary" onClick={() => setShow(true)}><FileCheck2 />
          {status === 'REJECTED' ? '补交材料' : '申请教师资格'}
        </button>}
      {show && <ApplicationDialog onClose={() => setShow(false)} onSaved={item => {
        setApplication(item)
        setShow(false)
        notify('已提交申请，请等待审核')
      }} />}
    </div>
  )
}

function ApplicationDialog({ onClose, onSaved }: { onClose: () => void; onSaved: (value: TeacherApplication) => void }) {
  const [file, setFile] = useState<File>()
  const [statement, setStatement] = useState('')
  const { busy, error, run, setError } = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!file || !statement.trim()) return setError('请选择工作证明并填写申请说明。')
    if (!/\.(pdf|png|jpe?g)$/i.test(file.name) || !file.size || file.size > 5 * 1024 * 1024) return setError('请提交有效的 PDF、PNG 或 JPEG 文件，最大 5 MiB。')
    const data = new FormData()
    data.append('proof', file)
    data.append('statement', statement.trim())
    void run(async () => onSaved(await send<TeacherApplication>('/teacher-applications', data)))
  }
  return (
    <Modal title="申请教师资格" busy={busy} onClose={onClose}>
      <form onSubmit={submit}>
        <fieldset className="modal-body form-stack" disabled={busy}>
          <label className="file-select">
            <input type="file" data-initial aria-label="工作证明" accept=".pdf,.png,.jpeg,.jpg" onChange={e => setFile(e.target.files?.[0])} />
            <FileUp /><strong>{file?.name || '选择工作证明'}</strong><small>PDF、PNG 或 JPEG，最大 5 MiB</small>
          </label>
          <label className="field"><span>申请说明</span>
            <textarea className="input" rows={4} maxLength={1000} value={statement} onChange={e => setStatement(e.target.value)}
              placeholder="说明任教机构、学科和证明用途" />
          </label>
          <small>提交前请遮盖证件号码等与审核无关的信息。</small>
          <Problem message={error} />
        </fieldset>
        <div className="modal-footer">
          <button type="button" className="btn" disabled={busy} onClick={onClose}>取消</button>
          <button type="submit" className="btn primary" disabled={busy}>{busy ? '提交中…' : '提交申请'}</button>
        </div>
      </form>
    </Modal>
  )
}

function Notifications() {
  const { messages, refresh } = useAccount()
  const { error, run, busy } = useAction()
  return (
    <div className="identity-body">
      <header className="section-heading"><h2>账号通知</h2>
        <button className="link" disabled={busy} onClick={() => run(async () => { await refresh() })}><RefreshCw />刷新通知</button>
      </header>
      <Problem message={error} />
      {!messages.length && !error && <p className="muted">暂无通知。</p>}
      {messages.map(m => <article className="account-message" key={m.id}>
        <h3>{!m.readAt && <i className="notify-dot" />}{m.title}</h3><p>{m.message}</p>
        <footer><small>{formatTime(m.createdAt)}</small>
          {!m.readAt && <button className="link" disabled={busy} onClick={() => run(async () => {
            await send('/notifications/' + key(m.id) + '/read')
            await refresh()
          })}><Check />标为已读</button>}
        </footer>
      </article>)}
    </div>
  )
}
