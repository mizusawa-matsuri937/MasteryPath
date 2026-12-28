import { useState } from 'react'
import { Download, FileText } from 'lucide-react'
import { ApiError, download, key, send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { Problem } from '../components/ui'
import type { List } from '../model'
import { formatTime } from '../study/types'
import { DecisionDialog, Identity, qualifications, Records, Refresh, Result } from './common'

type Decision = 'APPROVED' | 'REJECTED'
type Application = {
  id: string; accountId: string; displayName: string; username: string; status: 'PENDING' | Decision
  statement: string; proofName: string; submittedAt: string; decidedAt: string | null; reason: string | null
}

function Proof({ item }: { item: Application }) {
  const { run, busy, error } = useAction()
  return <div>
    <div className="admin-proof">
      <FileText /><span>{item.proofName}</span>
      <button className="link" disabled={busy} onClick={() =>
        void run(() => download('/teacher-applications/' + key(item.id) + '/proof', item.proofName))}>
        <Download />{busy ? '正在下载…' : '下载证明'}
      </button>
    </div>
    <Problem message={error} />
  </div>
}

export function Applications({ accountId }: { accountId: string }) {
  const [status, setStatus] = useState<Application['status']>('PENDING')
  const [review, setReview] = useState<{ item: Application; decision: Decision }>()
  const [message, setMessage] = useState('')
  const [conflict, setConflict] = useState('')
  const list = useResource<List<Application>>('/admin/teacher-applications?status=' + status)
  const approve = review?.decision === 'APPROVED'
  function reset() {
    setMessage('')
    setConflict('')
  }
  async function decide(reason: string) {
    if (!review) return
    const { item, decision } = review
    reset()
    try {
      await send('/admin/teacher-applications/' + key(item.id) + '/decision', { decision, reason })
      setMessage(qualifications[decision] + ' @' + item.username + ' 的申请，申请人可查看审核结果。')
    } catch (error) {
      if (!(error instanceof ApiError && error.code === 'ALREADY_REVIEWED')) throw error
      setConflict('其他管理员已处理该申请。请在已通过或已驳回列表中核对结果。')
    }
    setReview(undefined)
    list.reload()
  }
  return <>
    <div className="admin-toolbar">
      <div className="admin-filters" role="group" aria-label="审核状态">
        {(['PENDING', 'APPROVED', 'REJECTED'] as const).map(state =>
          <button key={state} aria-pressed={state === status} onClick={() => {
            reset()
            setStatus(state)
          }}>{qualifications[state]}</button>)}
      </div>
      <Refresh onClick={() => { reset(); list.reload() }} disabled={list.loading} />
    </div>
    <Result message={message} />
    <Problem message={conflict} />
    <Records key={status} resource={list} empty={'暂无' + qualifications[status] + '的教师申请'}>
      {item => <article className="admin-application">
        <div className="admin-line">
          <Identity person={item} />
          <small>提交于 <time dateTime={item.submittedAt}>{formatTime(item.submittedAt)}</time></small>
        </div>
        <p className="admin-statement">{item.statement}</p>
        <div className="admin-line">
          <Proof item={item} />
          {item.status === 'PENDING' && (item.accountId === accountId
            ? <small>需由其他管理员审核</small>
            : <div className="tools">
              <button className="btn compact" onClick={() => setReview({ item, decision: 'REJECTED' })}>驳回</button>
              <button className="btn compact primary" onClick={() => setReview({ item, decision: 'APPROVED' })}>通过</button>
            </div>)}
        </div>
        {item.status !== 'PENDING' && <div className="admin-outcome">
          <span className={'tag ' + (item.status === 'APPROVED' ? 'green' : 'red')}>{qualifications[item.status]}</span>
          <small>{formatTime(item.decidedAt)}</small>
          {item.reason && <p>{item.reason}</p>}
        </div>}
      </article>}
    </Records>
    {review && <DecisionDialog title={(approve ? '通过' : '驳回') + '教师资格申请'}
      confirm={approve ? '确认通过' : '确认驳回'} reasonLabel={approve ? '审核依据' : '驳回原因'}
      optional={approve} danger={!approve} onClose={() => setReview(undefined)} onSubmit={decide}
      hint="申请人可查看此说明，请勿填写证明中的敏感信息。">
      <div className="explain">
        <Identity person={review.item} />
        <p>{approve ? '请核实工作证明。通过后，该账号可建立教学班。' : '请说明需要补充的材料。申请人可修改后重新提交。'}</p>
      </div>
    </DecisionDialog>}
  </>
}
