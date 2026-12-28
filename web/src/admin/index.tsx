import { useEffect, useState } from 'react'
import { ClipboardCheck, History, SlidersHorizontal, UsersRound } from 'lucide-react'
import { Problem } from '../components/ui'
import { Accounts } from './Accounts'
import { Applications } from './Applications'
import { Audit } from './Audit'
import { Settings } from './Settings'
import './admin.css'

const tabs = {
  applications: { title: '教师审核', icon: ClipboardCheck, hint: '核对申请说明和工作证明后再作决定。审核结果将通知申请人。' },
  accounts: { title: '账号管理', icon: UsersRound, hint: '核实目标账号与操作依据。禁用、临时锁定和教师资格分别管理。' },
  settings: { title: '系统参数', icon: SlidersHorizontal, hint: '调整登录保护、学习规则与模型服务。保存前可核对每项变更的生效范围。' },
  audit: { title: '审计日志', icon: History, hint: '按北京时间查询操作人、对象与变更依据。日志至少保留 90 天。' },
}
type Props = { tab: keyof typeof tabs; accountId: string }

export function AdminPage({ tab, accountId }: Props) {
  return <section className="content admin-page">
    <div className="page-heading"><div><h1>系统管理</h1><p>{tabs[tab].hint}</p></div></div>
    <nav className="admin-tabs" aria-label="管理功能">
      {Object.entries(tabs).map(([name, { title, icon: Icon }]) =>
        <a key={name} href={'#/admin/' + name} aria-current={name === tab ? 'page' : undefined}><Icon />{title}</a>)}
    </nav>
    <Panel key={accountId + '/' + tab} tab={tab} accountId={accountId} />
  </section>
}

function Panel({ tab, accountId }: Props) {
  const [denied, setDenied] = useState(false)
  useEffect(() => {
    // Remove open dialogs and sensitive fields immediately while the shell rechecks identity.
    function revoke(event: Event) {
      const { path } = (event as CustomEvent<{ path: string }>).detail
      if (path.startsWith('/admin/') || path.startsWith('/teacher-applications/')) setDenied(true)
    }
    window.addEventListener('mp:access', revoke)
    return () => window.removeEventListener('mp:access', revoke)
  }, [])
  if (denied) return <Problem message="无权查看此内容或登录已失效。请确认管理员身份后重试。" retry={() => setDenied(false)} />
  if (tab === 'applications') return <Applications accountId={accountId} />
  if (tab === 'accounts') return <Accounts accountId={accountId} />
  if (tab === 'settings') return <Settings />
  return <Audit />
}
