import { useState, type FormEvent } from 'react'
import { Search } from 'lucide-react'
import { key, send } from '../api'
import { useResource } from '../components/hooks'
import type { List } from '../model'
import { formatTime } from '../study/types'
import { DecisionDialog, Identity, qualifications, Records, Result } from './common'

type Account = {
  id: string; displayName: string; username: string; isAdmin: boolean
  disabled: boolean; lockedUntil: string | null; qualification: keyof typeof qualifications
}
type Action = 'disable' | 'restore' | 'reset'
const actions = {
  disable: { label: '禁用账号', confirm: '确认禁用', effect: '立即禁止登录。该账号的已有会话将在下次受保护操作时被拦截。' },
  restore: { label: '恢复账号', confirm: '确认恢复', effect: '仅解除禁用，保留教师资格状态和未到期的临时锁定。' },
  reset: { label: '重置密码', confirm: '确认重置', effect: '该账号的所有登录会话将失效。重置密码不会解除禁用。' },
}

function ChangeAccount({ item, action, self, onSaved, onClose }: {
  item: Account; action: Action; self: boolean; onSaved: (message: string) => void; onClose: () => void
}) {
  const [password, setPassword] = useState('')
  const [repeat, setRepeat] = useState('')
  const reset = action === 'reset'
  const { label, effect, confirm } = actions[action]
  function validate() {
    if (reset && (!password.trim() || Array.from(password).length < 8 || Array.from(password).length > 128)) {
      return '新密码须为 8～128 个字符，不能全为空格。'
    }
    return reset && repeat !== password ? '两次输入的密码不一致。' : ''
  }
  async function save(reason: string) {
    const base = '/admin/accounts/' + key(item.id)
    if (reset) {
      await send(base + '/reset-password', { password, reason })
      if (self) {
        onClose()
        window.dispatchEvent(new Event('mp:login-required'))
        return
      }
    } else {
      await send(base + '/status', { disabled: action === 'disable', reason })
    }
    onSaved('@' + item.username + (reset ? ' 的密码已重置。' : action === 'disable' ? ' 已禁用。' : ' 已解除禁用。'))
  }
  return <DecisionDialog title={label} confirm={confirm} reasonLabel="操作依据" danger={action === 'disable'}
    validate={validate} onClose={onClose} onSubmit={save}>
    <div className="explain">
      <Identity person={item} />
      <p>{effect}</p>
      {self && <p>这是当前账号，重置后需重新登录。</p>}
    </div>
    {reset && <div className="admin-pair">
      <label className="field"><span>新密码</span>
        <input className="input" data-initial type="password" autoComplete="new-password"
          placeholder="8～128 个字符" value={password} onChange={e => setPassword(e.target.value)} />
      </label>
      <label className="field"><span>确认新密码</span>
        <input className="input" type="password" autoComplete="new-password"
          value={repeat} onChange={e => setRepeat(e.target.value)} />
      </label>
    </div>}
  </DecisionDialog>
}

export function Accounts({ accountId }: { accountId: string }) {
  const [query, setQuery] = useState('')
  const [applied, setApplied] = useState('')
  const [change, setChange] = useState<{ item: Account; action: Action }>()
  const [message, setMessage] = useState('')
  const list = useResource<List<Account>>('/admin/accounts' + (applied ? '?q=' + key(applied) : ''))
  function search(e: FormEvent) {
    e.preventDefault()
    setMessage('')
    if (applied === query.trim()) list.reload()
    setApplied(query.trim())
  }
  return <>
    <form className="admin-search" role="search" onSubmit={search}>
      <label className="input-icon"><Search />
        <input type="search" className="input" aria-label="搜索账号" placeholder="输入用户名或显示名称"
          value={query} onChange={e => setQuery(e.target.value)} />
      </label>
      <button className="btn primary" type="submit">查询</button>
      {(query || applied) && <button type="button" className="link" onClick={() => {
        setQuery('')
        setApplied('')
        setMessage('')
      }}>清空</button>}
    </form>
    {applied && <p className="admin-scope">“{applied}” 的查询结果</p>}
    <Result message={message} />
    <Records key={applied} resource={list} empty={applied ? '未找到匹配的账号，请更换关键词。' : '暂无账号'}>
      {item => <article className="admin-account">
        <div>
          <Identity person={item} />
          <small>{item.isAdmin && '管理员 · '}教师资格{qualifications[item.qualification]}</small>
        </div>
        <div className="admin-state">
          <span className={'tag ' + (item.disabled ? 'red' : 'green')}>{item.disabled ? '已禁用' : '已启用'}</span>
          {item.lockedUntil && <span className="tag orange">临时锁定至 {formatTime(item.lockedUntil)}</span>}
        </div>
        <div className="tools">
          <button className="link" onClick={() => setChange({ item, action: 'reset' })}>重置密码</button>
          {item.id === accountId ? <span className="tag">当前账号</span>
            : <button className="btn compact" onClick={() => setChange({ item, action: item.disabled ? 'restore' : 'disable' })}>
              {item.disabled ? '恢复账号' : '禁用账号'}
            </button>}
        </div>
      </article>}
    </Records>
    {change && <ChangeAccount {...change} self={change.item.id === accountId} onClose={() => setChange(undefined)}
      onSaved={result => { setChange(undefined); setMessage(result); list.reload() }} />}
  </>
}
