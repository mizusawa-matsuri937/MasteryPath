import { useEffect, useRef, useState, type FormEvent } from 'react'
import { BookOpenCheck, Bot, FileText, LockKeyhole, RotateCcw, Save, Target } from 'lucide-react'
import { ApiError, request, send } from '../api'
import { useAction, useLeaveGuard, useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import { DecisionDialog, Refresh, Result } from './common'
import {
  draftOf, labels, limits, parameters, validate, valuesOf,
  type Draft, type Numeric, type Parameter, type SettingsData, type Values,
} from './parameters'

const groups = [
  { title: '登录保护', icon: LockKeyhole, fields: ['loginAttempts', 'lockMinutes'],
    effect: '从下个失败计数周期起生效，不改变已有锁定或禁用状态。' },
  { title: '学习教练', icon: BookOpenCheck, fields: ['coachSteps'],
    effect: '仅新运行采用新上限。原有目标和上限保留，连错 3 次停止。' },
  { title: '掌握判定', icon: Target, fields: ['masteryThreshold'],
    effect: '下次有效判分起采用新阈值，历史成绩和判分依据保留。' },
  { title: '模型服务', icon: Bot, fields: ['model'],
    effect: '仅新请求使用所选模型，可用选项由当前部署提供。' },
  { title: '资料索引', icon: FileText, fields: ['chunkSize', 'chunkOverlap'],
    effect: '仅新索引使用此分段方式，历史引用不变。重叠须小于段长。' },
] as const

const endpoint = '/admin/settings'
const dirtyFields = (draft: Draft, data: SettingsData) => parameters.filter(name =>
  name === 'model' ? draft.model !== data.values.model : !draft[name] || Number(draft[name]) !== data.values[name],
)
const changed = (next: Values, data: SettingsData) => parameters.filter(name => next[name] !== data.values[name])

export function Settings() {
  const { value, loading, error, reload } = useResource<SettingsData>(endpoint)
  if (loading) return <Loading />
  return value ? <Editor initial={value} /> : <Problem message={error} retry={reload} />
}

function Editor({ initial }: { initial: SettingsData }) {
  const [data, setData] = useState(initial)
  const [draft, setDraft] = useState(() => draftOf(initial.values))
  const [review, setReview] = useState<'edit' | 'restore'>()
  const [incoming, setIncoming] = useState<SettingsData>()
  const [notice, setNotice] = useState('')
  const [conflict, setConflict] = useState('')
  const refresh = useAction()
  const dirty = dirtyFields(draft, data)
  const errors = validate(draft, data)
  const restoring = review === 'restore'
  const next = restoring ? data.defaults : valuesOf(draft)
  const updates = changed(next, data)
  const effects = groups.filter(group => group.fields.some(name => updates.includes(name)))
  const unavailable = !data.values.model || !data.models.includes(data.values.model)
  useLeaveGuard(!!dirty.length)
  const feedback = useRef<HTMLDivElement>(null)
  useEffect(() => {
    if (conflict || notice || refresh.error) feedback.current?.scrollIntoView?.({ block: 'nearest' })
  }, [conflict, notice, refresh.error])

  function update(name: Parameter, value: string | null) {
    setDraft({ ...draft, [name]: value })
    setNotice('')
  }
  function accept(latest: SettingsData, preserve = false) {
    const fresh = draftOf(latest.values)
    if (preserve) {
      // Never overwrite someone else's changes to fields this administrator did not edit.
      for (const name of dirty) {
        if (name === 'model') fresh.model = draft.model
        else fresh[name] = draft[name]
      }
    }
    setDraft(fresh)
    setData(latest)
    setIncoming(undefined)
    setConflict('')
    setNotice('')
    refresh.setError('')
  }
  function reload() {
    void refresh.run(async () => {
      const latest = await request<SettingsData>(endpoint)
      if (dirty.length && latest.revision !== data.revision) {
        setIncoming(latest)
      } else {
        accept(latest, !!dirty.length)
      }
    })
  }
  function preview(e: FormEvent<HTMLFormElement>) {
    e.preventDefault()
    const invalid = e.currentTarget.querySelector<HTMLElement>('[aria-invalid="true"]')
    if (invalid) return invalid.focus()
    if (!conflict && updates.length) setReview('edit')
  }
  async function save(reason: string) {
    try {
      const result = await send<SettingsData>(endpoint, { revision: data.revision, values: next, reason }, 'PUT')
      accept(result)
      setNotice((restoring ? '已恢复默认值。' : '参数已保存。') + effects.map(group => group.effect).join(''))
    } catch (error) {
      if (error instanceof ApiError && error.code === 'REVISION_CONFLICT') {
        setConflict('配置已被其他管理员修改，本次未保存。请重新读取并核对差异。')
      } else if (error instanceof ApiError && error.code === 'MODEL_UNAVAILABLE') {
        setConflict('所选模型已不可用，本次未保存。请重新读取可用模型。')
      } else {
        throw error
      }
    }
    setReview(undefined)
  }
  function numeric(name: Numeric) {
    const [min, max] = limits[name]
    const range = name === 'masteryThreshold' ? '大于 0 且不超过 1' : min + '～' + max
    return <label key={name} className="field">
      <span>{labels[name]}<small>默认 {data.defaults[name]}</small></span>
      <input className="input" type="number" aria-label={labels[name]} inputMode={name === 'masteryThreshold' ? 'decimal' : 'numeric'}
        min={min} max={max} step={name === 'masteryThreshold' ? 'any' : 1} value={draft[name]} placeholder={range}
        aria-invalid={!!errors[name]} aria-describedby={errors[name] ? name + '-error' : undefined}
        onChange={e => update(name, e.target.value)} />
      {errors[name] && <small id={name + '-error'} className="admin-invalid">{errors[name]}</small>}
    </label>
  }
  return <>
    <div className="admin-toolbar">
      <small>当前版本 {data.revision} · 所有修改确认后才会保存</small>
      <Refresh disabled={refresh.busy} onClick={reload} />
    </div>
    <div ref={feedback}>
      <Problem message={conflict}>
        <button className="link" type="button" onClick={reload} disabled={refresh.busy}>重新读取</button>
      </Problem>
      <Problem message={refresh.error} retry={reload} />
      <Result message={notice} />
    </div>
    <form className="admin-settings" onSubmit={preview} noValidate>
      <fieldset disabled={refresh.busy}>
        {groups.map(({ icon: Icon, fields, title, effect }) => <section className="admin-group" key={title}>
          <div className="admin-caption">
            <Icon />
            <div><h3>{title}</h3><p>{effect}</p></div>
          </div>
          <div className="admin-pair">
            {fields.map(name => name !== 'model' ? numeric(name) :
              <label key={name} className="field admin-model">
                <span>大语言模型</span>
                <select className="input" aria-label="大语言模型" value={draft.model || ''}
                  disabled={!data.models.length && draft.model === data.values.model} aria-invalid={!!errors.model}
                  onChange={e => update(name, e.target.value || null)}>
                  {unavailable && <option value={data.values.model || ''}>
                    {data.values.model ? data.values.model + '（未核验）' : '未配置模型'}
                  </option>}
                  {errors.model && <option disabled value={draft.model || ''}>{draft.model}（不可用）</option>}
                  {data.models.map(model => <option key={model} value={model}>{model}</option>)}
                </select>
                {errors.model ? <small className="admin-invalid">{errors.model}</small>
                  : unavailable && <small>{data.values.model ? '当前型号未核验' : '尚未配置模型'}，可保留原值并修改其他参数。</small>}
              </label>)}
          </div>
        </section>)}
      </fieldset>
      <div className="admin-settings-actions">
        <button type="button" className="link" disabled={!!conflict || refresh.busy || !changed(data.defaults, data).length}
          onClick={() => setReview('restore')}><RotateCcw />恢复默认值</button>
        <div className="tools">
          <button type="button" className="btn" disabled={!dirty.length || refresh.busy}
            onClick={() => { setDraft(draftOf(data.values)); setNotice('') }}>取消修改</button>
          <button className="btn primary" type="submit"
            disabled={!!conflict || refresh.busy || (!updates.length && !Object.keys(errors).length)}>
            <Save />保存修改
          </button>
        </div>
      </div>
    </form>
    {review && <DecisionDialog title={restoring ? '恢复默认值' : '确认参数变更'}
      reasonLabel="变更依据" confirm={restoring ? '确认恢复默认值' : '确认保存'}
      onClose={() => setReview(undefined)} onSubmit={save}>
      <div tabIndex={-1} data-initial={updates.length > 2 ? '' : undefined}>
        {restoring && !!dirty.length && <p>恢复成功后，未保存的修改也会丢弃。</p>}
        <table className="admin-changes">
          <thead><tr><th>参数</th><th>当前值</th><th>{restoring ? '默认值' : '新值'}</th></tr></thead>
          <tbody>{updates.map(name => <tr key={name}>
            <th scope="row">{labels[name]}</th>
            <td>{data.values[name] ?? '未配置'}</td>
            <td>{next[name] ?? '未配置'}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <div className="explain">{effects.map(group => <p key={group.title}>{group.effect}</p>)}</div>
    </DecisionDialog>}
    {incoming && <Modal title="核对最新配置" onClose={() => setIncoming(undefined)}>
      <div className="modal-body">
        <p>版本 {data.revision} 已更新到版本 {incoming.revision}。保留修改只会将你编辑过的参数带到新版草稿，仍需确认保存。</p>
        <table className="admin-changes">
          <thead><tr><th>参数</th><th>最新值</th><th>我的修改</th></tr></thead>
          <tbody>{dirty.map(name => <tr key={name}>
            <th scope="row">{labels[name]}</th>
            <td>{incoming.values[name] ?? '未配置'}</td><td>{draft[name] ?? '未配置'}</td>
          </tr>)}</tbody>
        </table>
      </div>
      <div className="modal-footer">
        <button className="btn" onClick={() => accept(incoming)}>采用最新配置</button>
        <button className="btn primary" data-initial onClick={() => accept(incoming, true)}>保留我的修改</button>
      </div>
    </Modal>}
  </>
}
