import { expect, test, vi } from 'vitest'
import samples from '../../fixtures/m1.json'
import { bootstrap, request, send } from '../src/api'

test('does not race anonymous first requests with session setup', async () => {
  let start!: () => void
  const gate = new Promise<void>(resolve => { start = resolve })
  const fetcher = vi.fn(async (url: string) => {
    if (url.endsWith('/session')) {
      await gate
      return Response.json({ learnerId: 'a' })
    }
    return Response.json(url.endsWith('/paths') ? samples.http.empty.body : samples.http.libraries.body)
  })
  vi.stubGlobal('fetch', fetcher)
  const data = bootstrap(new AbortController().signal)
  await Promise.resolve()
  expect(fetcher).toHaveBeenCalledTimes(1)
  start()
  expect(await data).toEqual({ session: { learnerId: 'a' }, paths: [], libraries: samples.http.libraries.body.items })
  expect(fetcher.mock.calls.map(c => c[0])).toEqual(['/api/v1/session','/api/v1/paths','/api/v1/libraries'])
})

test.each(['blank','forbidden','conflict','uploadError'] as const)('preserves server recovery codes for %s', async name => {
  const { body, status } = samples.http[name]
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json(body, { status })))
  await expect(request('/paths')).rejects.toMatchObject({ ...body, status })
})

test('keeps form data boundaries intact and supports 204', async () => {
  const fetcher = vi.fn().mockResolvedValue(new Response(null, { status: 204 }))
  vi.stubGlobal('fetch', fetcher)
  const form = new FormData()
  form.append('documentId','doc-a')
  await expect(send('/documents', form)).resolves.toBeUndefined()
  expect(fetcher.mock.calls[0][1]).toMatchObject({ method:'POST', credentials:'same-origin', body: form })
  expect(fetcher.mock.calls[0][1].headers).toBeUndefined()
})
