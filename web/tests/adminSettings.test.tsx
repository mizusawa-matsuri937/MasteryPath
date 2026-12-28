import { fireEvent, render, screen, within } from '@testing-library/react'
import userEvent from '@testing-library/user-event'
import { expect, test, vi } from 'vitest'
import { AdminPage } from '../src/admin'
import { draftOf, validate, type SettingsData } from '../src/admin/parameters'

const defaults = {
  loginAttempts: 5, lockMinutes: 15, coachSteps: 12, masteryThreshold: 0.8,
  model: 'model-one', chunkSize: 800, chunkOverlap: 80,
}
const config: SettingsData = { revision: 4, values: defaults, defaults, models: ['model-one', 'model-two'] }
const button = (name: string) => screen.getByRole('button', { name })
const input = (name: string) => screen.getByLabelText(name)
const change = (name: string, value: string) => fireEvent.change(input(name), { target: { value } })
const failure = (status: number, code: string, message: string) => Response.json({ code, message }, { status })

async function page(...responses: (SettingsData | Response)[]) {
  const fetcher = vi.fn(async (url: string, _init: RequestInit) => {
    const next = responses.shift()
    if (!next) throw new Error('Unexpected request ' + url)
    return next instanceof Response ? next : Response.json(next)
  })
  vi.stubGlobal('fetch', fetcher)
  const user = userEvent.setup()
  render(<AdminPage tab="settings" accountId="admin" />)
  await screen.findByLabelText('教练步数上限')
  expect(fetcher.mock.calls[0][0]).toBe('/api/v1/admin/settings')
  return { fetcher, user }
}

test('全部取值按服务端范围校验，空白重叠不能转成 0', () => {
  const draft = draftOf(defaults)
  const invalid = [
    { loginAttempts: '0' }, { loginAttempts: '101' }, { lockMinutes: '0' }, { lockMinutes: '1441' },
    { coachSteps: '1.5' }, { coachSteps: '0' }, { coachSteps: '13' }, { masteryThreshold: '0' },
    { masteryThreshold: '1.01' }, { chunkSize: '0' }, { chunkSize: '4001' }, { chunkOverlap: '800' },
    { chunkOverlap: '-1' }, { chunkOverlap: '' }, { model: 'not-deployed' },
  ]
  for (const patch of invalid) expect(Object.keys(validate({ ...draft, ...patch }, config))).toContain(Object.keys(patch)[0])
  expect(validate({ ...draft, chunkOverlap: '0', chunkSize: '1', masteryThreshold: '1', coachSteps: '1' }, config)).toEqual({})
  expect(validate({ ...draft, loginAttempts: '100', lockMinutes: '1440', chunkSize: '4000', chunkOverlap: '3999' }, config)).toEqual({})
})

test('七项配置预览涵盖各自生效范围，取消不写入，确认按完整修订号保存', async () => {
  const values = {
    loginAttempts: 4, lockMinutes: 30, coachSteps: 9, masteryThreshold: 0.75,
    model: 'model-two', chunkSize: 1200, chunkOverlap: 0,
  }
  const { fetcher, user } = await page(config, { ...config, revision: 5, values })
  change('连续输错次数', '4')
  change('锁定时长（分钟）', '30')
  change('教练步数上限', '9')
  change('掌握阈值', '0.75')
  await user.selectOptions(input('大语言模型'), 'model-two')
  change('段长（字符）', '1200')
  change('重叠（字符）', '0')
  await user.click(button('保存修改'))
  const dialog = screen.getByRole('dialog')
  expect(within(dialog).getAllByRole('row')).toHaveLength(8)
  for (const part of ['失败计数周期', '新运行', '下次有效判分', '新请求', '新索引']) expect(dialog).toHaveTextContent(part)
  await user.click(button('取消'))
  expect(input('掌握阈值')).toHaveValue(0.75)
  await user.click(button('保存修改'))
  await user.click(button('确认保存'))
  expect(screen.getByRole('alert')).toHaveTextContent('请填写变更依据')
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.type(input('变更依据'), ' 新学期调整 ')
  await user.click(button('确认保存'))
  expect(await screen.findByRole('status')).toHaveTextContent('下次有效判分')
  const [url, init] = fetcher.mock.calls[1]
  expect([url, init.method]).toEqual(['/api/v1/admin/settings', 'PUT'])
  expect(JSON.parse(String(init.body))).toEqual({ revision: 4, values, reason: '新学期调整' })
  expect(screen.getByText(/当前版本 5/)).toBeVisible()
  expect(button('保存修改')).toBeDisabled()
})

test('非法输入定位首个错误，取消还原原值，恢复默认从服务端 defaults 读取且需确认', async () => {
  const data = { ...config, values: { ...defaults, loginAttempts: 9, coachSteps: 6 } }
  const { fetcher, user } = await page(data, { ...config, revision: 5 })
  change('教练步数上限', '14')
  change('段长（字符）', '80')
  await user.click(button('保存修改'))
  expect(input('教练步数上限')).toHaveFocus()
  expect(input('重叠（字符）')).toHaveAccessibleDescription('重叠字符数必须小于段长。')
  await user.click(button('取消修改'))
  expect(input('教练步数上限')).toHaveValue(6)
  expect(input('段长（字符）')).toHaveValue(800)
  await user.click(button('恢复默认值'))
  await user.click(button('取消'))
  expect(input('教练步数上限')).toHaveValue(6)
  expect(fetcher).toHaveBeenCalledTimes(1)
  await user.click(button('恢复默认值'))
  await user.type(input('变更依据'), '恢复默认')
  await user.click(button('确认恢复默认值'))
  await screen.findByText(/已恢复默认值/)
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body))).toEqual({ values: defaults, revision: 4, reason: '恢复默认' })
  expect(input('教练步数上限')).toHaveValue(12)
})

test('修订冲突不自动覆盖，重新读取只带回亲自改过的参数，未改项采用最新版本', async () => {
  const latest = { ...config, revision: 5, values: { ...defaults, loginAttempts: 7, chunkSize: 700, coachSteps: 10 } }
  const updated = { ...latest, revision: 6, values: { ...latest.values, coachSteps: 8 } }
  const { fetcher, user } = await page(config, failure(409, 'REVISION_CONFLICT', '配置已变更'), latest, updated)
  change('连续输错次数', '05')
  change('教练步数上限', '8')
  await user.click(button('保存修改'))
  await user.type(input('变更依据'), '本轮调整')
  await user.click(button('确认保存'))
  expect(await screen.findByRole('alert')).toHaveTextContent('其他管理员')
  expect(button('保存修改')).toBeDisabled()
  await user.click(button('重新读取'))
  const compare = await screen.findByRole('dialog', { name: '核对最新配置' })
  expect(compare).toHaveTextContent('10')
  expect(compare).toHaveTextContent('8')
  await user.click(button('保留我的修改'))
  expect(input('连续输错次数')).toHaveValue(7)
  expect(input('段长（字符）')).toHaveValue(700)
  expect(input('教练步数上限')).toHaveValue(8)
  expect(fetcher).toHaveBeenCalledTimes(3)
  await user.click(button('保存修改'))
  await user.type(input('变更依据'), '核对新配置')
  await user.click(button('确认保存'))
  await screen.findByText(/参数已保存/)
  expect(JSON.parse(String(fetcher.mock.calls[3][1].body))).toEqual({
    revision: 5, values: updated.values, reason: '核对新配置',
  })
})

test('模型中途下线后重读列表，保留原有不可用模型仍可修改其他参数', async () => {
  const offline = { ...config, models: [] }
  const values = { ...defaults, lockMinutes: 20 }
  const { fetcher, user } = await page(config, failure(422, 'MODEL_UNAVAILABLE', '服务断开'), offline,
    { ...offline, revision: 5, values })
  await user.selectOptions(input('大语言模型'), 'model-two')
  change('锁定时长（分钟）', '20')
  await user.click(button('保存修改'))
  await user.type(input('变更依据'), '调整服务')
  await user.click(button('确认保存'))
  expect(await screen.findByRole('alert')).toHaveTextContent('模型已不可用')
  await user.click(button('重新读取'))
  await screen.findByText(/所选模型不可用/)
  await user.selectOptions(input('大语言模型'), 'model-one')
  expect(input('大语言模型')).toBeDisabled()
  await user.click(button('保存修改'))
  await user.type(input('变更依据'), '仅改锁定时长')
  await user.click(button('确认保存'))
  await screen.findByText(/参数已保存/)
  expect(JSON.parse(String(fetcher.mock.calls[3][1].body)).values).toEqual(values)
})

test('未部署模型时可修改其他项，存储失败不换版本，失权立即清除旧值和原因', async () => {
  const values = { ...defaults, model: null }
  const { fetcher, user } = await page({ ...config, values, defaults: values, models: [] },
    failure(503, 'STORAGE_UNAVAILABLE', '写入失败'), failure(403, 'ACCESS_DENIED', '无权访问'))
  expect(input('大语言模型')).toBeDisabled()
  change('掌握阈值', '0.7')
  await user.click(button('保存修改'))
  await user.type(input('变更依据'), '新阈值')
  await user.click(button('确认保存'))
  expect(await screen.findByRole('alert')).toHaveTextContent('写入失败')
  expect(screen.getByText(/当前版本 4/)).toBeInTheDocument()
  expect(input('变更依据')).toHaveValue('新阈值')
  expect(JSON.parse(String(fetcher.mock.calls[1][1].body)).values.model).toBeNull()
  await user.click(button('确认保存'))
  expect(await screen.findByRole('alert')).toHaveTextContent('无权')
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument()
  expect(screen.queryByLabelText('掌握阈值')).not.toBeInTheDocument()
  expect(screen.queryByText('新阈值')).not.toBeInTheDocument()
})
