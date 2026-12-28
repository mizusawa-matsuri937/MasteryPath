import { act, render, renderHook, screen } from '@testing-library/react'
import { afterEach, beforeEach, expect, it, vi } from 'vitest'
import { SavedPhoto, usePhoto } from './Photo'
import { maxImageBytes, preparePhoto } from './preparePhoto'

const file = () => new File(['synthetic'], 'temporary.jpg', { type: 'image/jpeg' })
const revoked = vi.fn()
const uploaded = vi.fn()
beforeEach(() => {
  uploaded.mockReset()
  revoked.mockReset()
  vi.stubGlobal('URL', class extends URL {
    static createObjectURL = () => 'blob:synthetic'
    static revokeObjectURL = revoked
  })
  vi.stubGlobal('fetch', uploaded)
})
afterEach(() => vi.useRealTimers())

it('compresses oversized camera input locally and releases the preview buffer', async () => {
  vi.stubGlobal('Image', class {
    naturalWidth = 4000
    naturalHeight = 3000
    decode = async () => {}
  })
  const draw = vi.fn()
  vi.spyOn(HTMLCanvasElement.prototype, 'getContext').mockReturnValue(
    { drawImage: draw, fillRect: vi.fn() } as unknown as CanvasRenderingContext2D,
  )
  let pass = 0
  vi.spyOn(HTMLCanvasElement.prototype, 'toBlob').mockImplementation(done =>
    done(new Blob([pass++ ? 'resized' : new Uint8Array(maxImageBytes + 1)], { type: 'image/jpeg' })))
  const copy = await preparePhoto(new File([new Uint8Array(maxImageBytes + 1)], 'large.png', { type: 'image/png' }))
  expect(copy.size).toBeLessThanOrEqual(maxImageBytes)
  expect(draw).toHaveBeenCalledTimes(2)
  expect(revoked).toHaveBeenCalledTimes(1)
  expect(uploaded).not.toHaveBeenCalled()
  await expect(preparePhoto(new File(['x'], 'bad.gif', { type: 'image/gif' }))).rejects.toMatchObject({ code: 'INVALID_IMAGE' })
})

it('switches to manual entry after five seconds and never replaces text with a late result', async () => {
  vi.useFakeTimers()
  let finish!: (response: Response) => void
  uploaded.mockImplementation(() => new Promise<Response>(resolve => { finish = resolve }))
  const fill = vi.fn()
  const { result } = renderHook(() => usePhoto('course', fill))
  const original = file()
  await act(async () => result.current.choose(original))
  expect(uploaded).not.toHaveBeenCalled()
  let pending!: Promise<void>
  act(() => { pending = result.current.recognize() })
  expect((uploaded.mock.calls[0][1].body as FormData).get('scopeId')).toEqual('course')
  expect((uploaded.mock.calls[0][1].body as FormData).get('file')).toHaveProperty('name', 'question.jpg')
  act(() => { vi.advanceTimersByTime(4999) })
  expect(result.current.busy).toBe('ocr')
  act(() => { vi.advanceTimersByTime(1) })
  expect(result.current.message).toContain('5 秒')
  expect(result.current.original).toBe(original)
  await act(async () => {
    finish(Response.json({ code: 'OK', imageId: 'img', text: '迟到的文字' }))
    await pending
  })
  expect(fill).not.toHaveBeenCalled()
  expect(result.current.imageId).toBe('img')
})

it('retains local input after network failure and ignores a discarded photo response', async () => {
  const fill = vi.fn()
  const { result } = renderHook(() => usePhoto('course', fill))
  const original = file()
  await act(async () => result.current.choose(original))
  uploaded.mockRejectedValueOnce(new Error('offline'))
  await act(async () => result.current.recognize())
  expect(result.current.original).toBe(original)
  expect(result.current.problem).toContain('原图')
  uploaded.mockResolvedValueOnce(Response.json({ code: 'OK', imageId: 'old', text: '上张题图' }))
  await act(async () => {
    const pending = result.current.recognize()
    result.current.choose(undefined)
    await pending
  })
  expect(fill).not.toHaveBeenCalled()
  expect(result.current.imageId).toBeUndefined()
  expect(result.current.original).toBeUndefined()
})

it('reads saved photos through the authenticated transport, releases them and never invokes OCR', async () => {
  uploaded.mockResolvedValueOnce(new Response('picture', { headers: { 'Content-Type': 'image/png' } }))
  const view = render(<SavedPhoto id="image1" />)
  expect(await screen.findByAltText('错题原图')).toHaveAttribute('src', 'blob:synthetic')
  expect(uploaded).toHaveBeenCalledOnce()
  expect(uploaded).toHaveBeenCalledWith('/api/v1/mistakes/images/image1', expect.objectContaining({ cache: 'no-store' }))
  view.unmount()
  expect(revoked).toHaveBeenCalledWith('blob:synthetic')
})
