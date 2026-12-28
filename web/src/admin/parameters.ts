export const labels = {
  loginAttempts: '连续输错次数',
  lockMinutes: '锁定时长（分钟）',
  coachSteps: '教练步数上限',
  masteryThreshold: '掌握阈值',
  model: '大语言模型',
  chunkSize: '段长（字符）',
  chunkOverlap: '重叠（字符）',
}
export type Parameter = keyof typeof labels
export type Numeric = Exclude<Parameter, 'model'>
export type Values = Record<Numeric, number> & { model: string | null }
export type SettingsData = { values: Values; defaults: Values; revision: number; models: string[] }
export type Draft = Record<Numeric, string> & { model: string | null }

export const limits: Record<Numeric, [number, number]> = {
  loginAttempts: [1, 100],
  lockMinutes: [1, 1440],
  coachSteps: [1, 12],
  masteryThreshold: [0, 1],
  chunkSize: [1, 4000],
  chunkOverlap: [0, 3999],
}

export const parameters = Object.keys(labels) as Parameter[]
export const numeric = Object.keys(limits) as Numeric[]

export function draftOf(values: Values): Draft {
  return {
    loginAttempts: String(values.loginAttempts),
    lockMinutes: String(values.lockMinutes),
    coachSteps: String(values.coachSteps),
    masteryThreshold: String(values.masteryThreshold),
    chunkSize: String(values.chunkSize),
    chunkOverlap: String(values.chunkOverlap),
    model: values.model,
  }
}

export function validate(draft: Draft, data: SettingsData): Partial<Record<Parameter, string>> {
  const errors: Partial<Record<Parameter, string>> = {}
  for (const name of numeric) {
    const number = Number(draft[name])
    const [min, max] = limits[name]
    if (name === 'masteryThreshold') {
      if (!(number > 0 && number <= 1)) errors[name] = '须大于 0 且不超过 1。'
    } else if (!draft[name] || !Number.isInteger(number) || number < min || number > max) {
      errors[name] = '请输入 ' + min + '～' + max + ' 的整数。'
    }
  }
  if (!errors.chunkOverlap && !errors.chunkSize && Number(draft.chunkOverlap) >= Number(draft.chunkSize)) {
    errors.chunkOverlap = '重叠字符数必须小于段长。'
  }
  if (draft.model !== data.values.model && (!draft.model || !data.models.includes(draft.model))) {
    errors.model = '所选模型不可用。请保留当前模型或选择其他可用模型。'
  }
  return errors
}

export function valuesOf(draft: Draft): Values {
  return {
    loginAttempts: Number(draft.loginAttempts),
    lockMinutes: Number(draft.lockMinutes),
    coachSteps: Number(draft.coachSteps),
    masteryThreshold: Number(draft.masteryThreshold),
    chunkSize: Number(draft.chunkSize),
    chunkOverlap: Number(draft.chunkOverlap),
    model: draft.model,
  }
}
