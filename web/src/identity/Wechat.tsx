import { useEffect, useState, type FormEvent } from 'react'
import { Bell, ChevronRight, QrCode, RefreshCw, Smartphone } from 'lucide-react'
import { QRCodeSVG } from 'qrcode.react'
import { ApiError, errorText, request, send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { Confirm, Loading, Modal, Problem } from '../components/ui'
import { useAccount, type Identity } from './session'

type Status = {
  loginAvailable: boolean; templateId: string | null; linked: boolean
  subscribed: boolean; remaining: number
}
type Purpose = 'LOGIN' | 'BIND'
type Challenge = { challengeId: string; payload: string; purpose: Purpose; expiresAt: string }
type Poll = { status: 'PENDING' } | { status: 'CONFIRM_BINDING' } | { status: 'APPROVED'; identity: Identity }
type Pairing = { confirm: (pairingCode: string) => Promise<void> }

const expiry = new Intl.DateTimeFormat('zh-CN', {
  timeZone: 'Asia/Shanghai', hour: '2-digit', minute: '2-digit', second: '2-digit', hourCycle: 'h23',
})

function qrProblem(error: unknown) {
  if (error instanceof ApiError) {
    if (error.code === 'QR_EXPIRED') return '二维码已过期，请刷新后重新扫码。'
    if (error.code === 'QR_CANCELLED') return '本次扫码已取消，请重新发起。'
  }
  return errorText(error)
}

export function WechatDialog({ purpose, returnTo = '#/account', onClose }: {
  purpose: Purpose; returnTo?: string; onClose: () => void
}) {
  const { me, changed } = useAccount()
  const [qr, setQr] = useState<Challenge>()
  const [pairing, setPairing] = useState<Pairing>()
  const [error, setError] = useState('')
  const [generation, setGeneration] = useState(0)
  const accountId = me.account?.id
  const login = purpose === 'LOGIN'
  useEffect(() => {
    const controller = new AbortController()
    const { signal } = controller
    let pending = ''
    let timer: number | undefined

    function cancel() {
      if (!pending) return
      const challengeId = pending
      pending = ''
      // A replacement also invalidates this challenge server-side if offline.
      void send('/wechat/qr/cancel', { challengeId }).catch(() => {})
    }
    function fail(reason: unknown) {
      if (signal.aborted) return
      setQr(undefined)
      setPairing(undefined)
      setError(qrProblem(reason))
    }
    function schedule() {
      timer = window.setTimeout(() => { void poll().catch(fail) }, 2500)
    }
    async function confirm(pairingCode: string) {
      try {
        await poll(pairingCode)
      } catch (e) {
        if (signal.aborted) return
        if (e instanceof ApiError && [401, 403, 409, 410, 423].includes(e.status)) return fail(e)
        throw e
      }
    }
    async function poll(pairingCode?: string) {
      const result = await request<Poll>('/wechat/qr/poll', {
        signal, method: 'POST', headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ challengeId: pending, pairingCode }),
      })
      if (signal.aborted) return
      if (result.status === 'PENDING' && !pairingCode) return schedule()
      if (!login && result.status === 'CONFIRM_BINDING' && !pairingCode) {
        setQr(undefined)
        setPairing({ confirm })
        return
      }
      if (result.status !== 'APPROVED' || !result.identity?.account?.id ||
          (!login && (!pairingCode || result.identity.account.id !== accountId))) {
        throw new ApiError(502, 'INVALID_RESPONSE', '无法确认扫码身份，请重新登录。')
      }
      pending = ''
      const identity = result.identity
      // Never transfer old guest work automatically or cache an identity from the scanner.
      const destination = identity.canClaim || identity.claimConflict || returnTo === '#/' ? '#/account' : returnTo
      changed(login ? destination : '#/account/wechat')
    }
    async function start() {
      if (login) {
        const status = await request<Status>('/wechat/status', { signal })
        if (signal.aborted) return
        if (!status.loginAvailable) return setError('微信登录尚未配置，请使用账号密码登录。')
      }
      // A close during creation still needs to cancel the newly issued code.
      const issued = await send<Challenge>('/wechat/qr', { purpose })
      pending = issued.challengeId
      if (signal.aborted) return cancel()
      if (!pending || issued.purpose !== purpose || issued.payload !== 'masterypath://wechat/' + pending ||
          !Number.isFinite(Date.parse(issued.expiresAt))) {
        throw new ApiError(502, 'INVALID_RESPONSE', '二维码信息不完整，请重新获取。')
      }
      setQr(issued)
      schedule()
    }
    void start().catch(fail)
    return () => {
      controller.abort()
      window.clearTimeout(timer)
      cancel()
    }
  }, [generation, purpose, accountId, changed, login, returnTo])

  function retry() {
    setQr(undefined)
    setError('')
    setGeneration(value => value + 1)
  }

  if (pairing) return <PairingDialog confirm={pairing.confirm} onClose={onClose} />
  return <Modal title={login ? '微信扫码登录' : '关联微信'} onClose={onClose}>
    <div className="modal-body wechat-challenge">
      <p>{login ? '登录 MasteryPath 小程序，打开「我的」里的「扫一扫」，扫码后在手机上确认。'
        : '打开 MasteryPath 小程序，选择「扫码绑定已有账号」或在「我的」里使用「扫一扫」。'}</p>
      {login ? <small>首次使用时，请先在手机端确认创建账号或关联已有账号。</small>
        : <small>即将关联“{me.account?.displayName}” @{me.account?.username}。扫码后请在此输入配对码，不要转发二维码。</small>}
      {qr ? <>
        <div className="wechat-code">
          <QRCodeSVG value={qr.payload} level="M" marginSize={4} role="img"
            aria-label={login ? '微信登录二维码' : '微信关联二维码'} />
        </div>
        <p role="status">等待手机确认 · 北京时间 <time dateTime={qr.expiresAt}>{expiry.format(new Date(qr.expiresAt))}</time> 失效</p>
      </> : !error && <Loading>正在获取二维码…</Loading>}
      <Problem message={error} />
    </div>
    <div className="modal-footer">
      <button type="button" data-initial className="btn" onClick={onClose}>{login ? '改用密码登录' : '取消关联'}</button>
      <button type="button" className="btn primary" onClick={retry} disabled={!error && !qr}>
        <RefreshCw />{error ? '重试' : '刷新二维码'}
      </button>
    </div>
  </Modal>
}

function PairingDialog({ confirm, onClose }: Pairing & { onClose: () => void }) {
  const { me } = useAccount()
  const [code, setCode] = useState('')
  const { busy, error, run, setError } = useAction()
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!/^[0-9]{6}$/.test(code)) return setError('请输入完整的 6 位数字配对码。')
    void run(async () => {
      setCode('')
      await confirm(code)
    })
  }
  return <Modal title="确认关联微信" busy={busy} onClose={onClose}>
    <form onSubmit={submit}>
      <div className="modal-body form-stack">
        <p className="explain">当前账号为 @{me.account?.username}。请核对小程序上的名称是否为“{me.account?.displayName}”。如不一致，请取消关联。</p>
        <label className="field">
          <span>小程序配对码</span>
          <input className="input wechat-pairing" data-initial aria-label="小程序配对码" type="text"
            inputMode="numeric" maxLength={6} autoComplete="off" disabled={busy}
            value={code} placeholder="6 位数字" onChange={e => { setCode(e.target.value); setError('') }} />
          <small>输入自己手机上的 6 位数字，勿告知他人。连续输错 5 次须重新扫码。</small>
        </label>
        <Problem message={error} />
      </div>
      <div className="modal-footer">
        <button type="button" className="btn" disabled={busy} onClick={onClose}>取消关联</button>
        <button type="submit" className="btn primary" disabled={busy}>{busy ? '正在确认…' : '确认关联'}</button>
      </div>
    </form>
  </Modal>
}

export function WechatPage() {
  const state = useResource<Status>('/wechat/status')
  if (state.loading) return <Loading>正在读取微信关联状态…</Loading>
  if (!state.value) return <Problem message={state.error} retry={state.reload} />
  return <Preferences initial={state.value} reload={state.reload} />
}

function Preferences({ initial, reload }: { initial: Status; reload: () => void }) {
  const [status, setStatus] = useState(initial)
  const [binding, setBinding] = useState(false)
  const [confirm, setConfirm] = useState(false)
  const [notice, setNotice] = useState('')
  const { run, busy, error, setError } = useAction()
  const { loginAvailable, linked, subscribed, remaining, templateId } = status

  function unsubscribe() {
    void run(async () => {
      const fresh = await send<Status>('/wechat/subscription', { enabled: false })
      if (fresh.subscribed) return setError('订阅状态尚未更新，请稍后重试。')
      setStatus(fresh)
      setConfirm(false)
      setNotice('已取消微信复习摘要，站内复习安排保持不变。')
    })
  }

  return <div className="identity-body wechat-settings">
    <div className="section-heading">
      <h2>微信与复习摘要</h2>
      <button className="link" onClick={reload} disabled={busy}><RefreshCw />刷新状态</button>
    </div>
    <section className="wechat-row">
      <Smartphone />
      <div>
        <h3>微信登录 <span className={'tag ' + (linked ? 'green' : '')}>{linked ? '已关联' : '未关联'}</span></h3>
        <p>{!loginAvailable ? '微信登录尚未配置，请继续使用账号密码登录。'
          : linked ? '可以用已关联的微信，在小程序内扫码登录网页版。'
            : '使用密码登录后，可将当前账号与本人的微信关联。请在手机上核对账号后确认。'}</p>
      </div>
      {loginAvailable && !linked && <button className="btn compact" onClick={() => setBinding(true)}>
        <QrCode />关联微信
      </button>}
    </section>
    <section className="wechat-row">
      <Bell />
      <div>
        <h3>到期知识点摘要 <span className={'tag ' + (subscribed ? 'green' : '')}>
          {subscribed ? '已订阅 · 剩余 ' + remaining + ' 次' : '未订阅'}
        </span></h3>
        <p>有知识点到期时，每天最多提醒一次。打开消息可查看最新复习清单。</p>
        <p>{!templateId ? '尚未配置提醒模板，站内复习清单仍可使用。'
          : !linked ? '请先关联微信，再到小程序授权订阅。'
            : '如需增加提醒次数，请在小程序中授权订阅。'}</p>
        {notice && <p className="wechat-notice" role="status">{notice}</p>}
      </div>
      {subscribed && <button className="btn compact" onClick={() => { setError(''); setConfirm(true) }}>取消订阅</button>}
    </section>
    <a className="link" href="#/reviews">查看待复习清单<ChevronRight /></a>
    {binding && <WechatDialog purpose="BIND" onClose={() => setBinding(false)} />}
    {confirm && <Confirm title="取消微信复习摘要？" submit="确认取消订阅" onConfirm={unsubscribe}
      error={error} busy={busy} onClose={() => setConfirm(false)}>
      剩余的 {remaining} 次授权将失效。站内复习安排不会改变，需要再次接收时可在小程序重新授权。
    </Confirm>}
  </div>
}
