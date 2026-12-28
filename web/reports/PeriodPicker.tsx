import { useState } from 'react'
import { CalendarDays } from 'lucide-react'
import { earliest, periodError, recent, type Period } from './data'

type Props = { today: string; value: Period; apply: (range: Period) => void }

export function PeriodPicker({ today, value, apply }: Props) {
  const presets = [7, 30]
  const active = presets.find(days => value.start === recent(today, days).start && value.end === today)
  const [editing, setEditing] = useState(!active)
  const [draft, setDraft] = useState(value)
  const [error, setError] = useState('')
  function choose(period: Period) {
    setEditing(false)
    setError('')
    setDraft(period)
    apply(period)
  }
  return <>
    <fieldset className="rpt-period">
      <legend>统计期间</legend>
      <div className="rpt-choices">
        {presets.map(days => <button type="button" key={days} aria-pressed={!editing && active === days}
          onClick={() => choose(recent(today, days))}>近 {days} 天</button>)}
        <button type="button" aria-expanded={editing} aria-pressed={!active || editing}
          onClick={() => { setEditing(!editing); setDraft(value); setError('') }}>
          <CalendarDays />自定义</button>
      </div>
    </fieldset>
    {editing && <form className="rpt-custom" noValidate onSubmit={event => {
      event.preventDefault()
      const problem = periodError(draft, today)
      if (problem) setError(problem)
      else choose(draft)
    }}>
      {(['start', 'end'] as const).map(field => <label className="field" key={field}>
        <span>{field === 'start' ? '开始日期' : '结束日期'}</span>
        <input className="input" type="date" required min={earliest} max={today}
          value={draft[field]} onChange={event => {
            setDraft({ ...draft, [field]: event.target.value })
            setError('')
          }} />
      </label>)}
      <button className="btn primary" type="submit">查看报告</button>
      <p className="rpt-period-tip">按北京时间统计，包含开始和结束当天。</p>
      {!!error && <p role="alert" className="rpt-period-error">{error}</p>}
    </form>}
  </>
}
