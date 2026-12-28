import { useEffect, useRef, useState } from 'react'
import { Camera, ImagePlus, Maximize2, ScanText, X } from 'lucide-react'
import { errorText, key, request, transport } from '../src/api'
import { IconButton, Loading, Modal, Problem } from '../src/components/ui'
import { preparePhoto } from './preparePhoto'

type Ocr = { imageId: string; text: string; code: string; notice: string | null }

function Picture({ file }: { file: Blob }) {
  const [large, setLarge] = useState(false)
  const [image, setImage] = useState<{ file: Blob; url: string }>()
  useEffect(() => {
    const url = URL.createObjectURL(file)
    setImage({ file, url })
    return () => URL.revokeObjectURL(url)
  }, [file])
  if (image?.file !== file) return null
  return <>
    <button type="button" className="mk-picture" onClick={() => setLarge(true)} aria-label="放大题图">
      <img src={image.url} alt="错题原图" /><span><Maximize2 />放大</span>
    </button>
    {large && <Modal title="查看题图" size="wide" onClose={() => setLarge(false)}>
      <div className="modal-body mk-full-photo"><img src={image.url} alt="放大的错题原图" /></div>
    </Modal>}
  </>
}

export function SavedPhoto({ id }: { id: string }) {
  const [photo, setPhoto] = useState<Blob>()
  const [error, setError] = useState('')
  const [version, retry] = useState(0)
  useEffect(() => {
    const controller = new AbortController()
    setError('')
    setPhoto(undefined)
    transport('/mistakes/images/' + key(id), { signal: controller.signal }, res => res.blob()).then(
      file => { if (!controller.signal.aborted) setPhoto(file) },
      reason => { if (!controller.signal.aborted) setError(errorText(reason)) },
    )
    return () => controller.abort()
  }, [id, version])
  return photo ? <Picture file={photo} /> : error
    ? <Problem message={error} retry={() => retry(n => n + 1)} />
    : <Loading>正在读取题图…</Loading>
}

export function usePhoto(course: string, fillBlank: (text: string) => void) {
  const [original, setOriginal] = useState<File>()
  const [ready, setReady] = useState<Blob>()
  const [busy, setBusy] = useState<'prepare' | 'ocr'>()
  const [imageId, setImageId] = useState<string>()
  const [text, setText] = useState('')
  const [message, setMessage] = useState('')
  const [problem, setProblem] = useState('')
  const current = useRef<AbortController | null>(null)
  useEffect(() => () => current.current?.abort(), [])

  function start() {
    current.current?.abort()
    const controller = new AbortController()
    current.current = controller
    setMessage('')
    setText('')
    setProblem('')
    return controller
  }

  function choose(file?: File) {
    const { signal } = start()
    setOriginal(file)
    setReady(undefined)
    setImageId(undefined)
    setBusy(file ? 'prepare' : undefined)
    if (!file) return
    preparePhoto(file).then(
      blob => { if (!signal.aborted) setReady(blob) },
      error => { if (!signal.aborted) setProblem(errorText(error)) },
    ).finally(() => { if (!signal.aborted) setBusy(undefined) })
  }

  async function recognize() {
    if (!ready || busy) return
    const controller = start()
    const { signal } = controller
    const form = new FormData()
    form.set('scopeId', course)
    form.set('file', ready, ready.type === 'image/png' ? 'question.png' : 'question.jpg')
    setBusy('ocr')
    // The service can still acknowledge storage of a timed-out image. A late response
    // must never change the text once the student has switched to manual entry.
    let late = false
    const manual = window.setTimeout(() => {
      if (signal.aborted) return
      late = true
      setBusy(undefined)
      setMessage('识别已超过 5 秒。请对照原图手动填写，已填内容会保留。')
    }, 5000)
    const stop = window.setTimeout(() => {
      if (signal.aborted) return
      controller.abort()
      setBusy(undefined)
      setProblem('未收到题图保存确认。请重试，或移除题图后仅保存文字。')
    }, 15_000)
    const clear = () => { window.clearTimeout(manual); window.clearTimeout(stop) }
    signal.addEventListener('abort', clear, { once: true })
    try {
      const result = await request<Ocr>('/mistakes/ocr', { method: 'POST', body: form, signal })
      if (signal.aborted) return
      if (result.imageId) setImageId(result.imageId)
      if (late || result.code !== 'OK' || !result.text.trim()) {
        setMessage(result.notice || '未能及时识别文字，请对照原图手动填写。')
        return
      }
      setText(result.text)
      if (result.text.length <= 4000) {
        fillBlank(result.text)
        setMessage('识别完成。请对照原图校对题干和作答。')
      } else setMessage('识别文字超过 4000 字，请从下方复制所需片段。')
    } catch (error) {
      if (!signal.aborted) setProblem(errorText(error) + ' 原图和文字已保留，可重试或移除题图。')
    } finally {
      clear()
      if (!signal.aborted) setBusy(undefined)
    }
  }

  return { original, ready, busy, imageId, text, message, problem, choose, recognize }
}

export function PhotoInput({ photo }: { photo: ReturnType<typeof usePhoto> }) {
  const pick = (camera: boolean) =>
    <label className="btn mk-picker">
      {camera ? <Camera /> : <ImagePlus />}{camera ? '拍照' : '选择图片'}
      <input type="file" accept="image/jpeg,image/png" capture={camera ? 'environment' : undefined}
        aria-label={camera ? '拍照录题' : '上传题图'} data-testid={camera ? 'mistake-camera' : 'mistake-file'}
        onChange={event => {
          const file = event.currentTarget.files?.[0]
          event.currentTarget.value = ''
          if (file) photo.choose(file)
        }} />
    </label>

  return <aside className="mk-photo" aria-label="题目照片">
    <div className="mk-split">
      <h3>题图 <small>选填</small></h3>
      {photo.original && <IconButton label="移除题图" onClick={() => photo.choose()}><X /></IconButton>}
    </div>
    {photo.original ? <Picture key={photo.original.lastModified} file={photo.original}/> :
      <p>只拍题目区域，避开姓名和学号。图片会先在本机处理，点击识别后才上传。</p>}
    <div className="mk-actions">{pick(true)}{pick(false)}</div>
    {!photo.original && <small>支持 JPEG、PNG，超过 2 MB 会自动压缩。</small>}
    {photo.original && <button type="button" className="btn mk-scan" data-testid="mistake-ocr"
      disabled={!!photo.busy || !photo.ready} onClick={() => void photo.recognize()}>
      <ScanText />{photo.busy === 'prepare' ? '正在准备图片…' : photo.busy === 'ocr' ? '正在识别…' : photo.imageId ? '重新识别' : '识别题图'}
    </button>}
    {photo.message && <p role="status">{photo.message}</p>}
    <Problem message={photo.problem} />
    {photo.text && <details className="mk-recognition">
      <summary>查看识别文字</summary>
      <p>{photo.text}</p>
    </details>}
  </aside>
}
