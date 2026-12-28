import { useEffect, useRef, useState, type ChangeEvent } from 'react'
import { Camera, ImagePlus, Square } from 'lucide-react'
import { Problem } from '../components/ui'
import { inviteNumber } from './model'

type Decoder = typeof import('jsqr')['default']
function readImage(source: CanvasImageSource, w: number, h: number, decode: Decoder) {
  if (!w || !h) return ''
  const canvas = document.createElement('canvas')
  const ratio = Math.min(1400 / Math.max(w, h), 1)
  canvas.width = Math.max(1, Math.floor(w * ratio))
  canvas.height = Math.max(1, Math.floor(h * ratio))
  const context = canvas.getContext('2d', { willReadFrequently: true })
  if (!context) return ''
  context.drawImage(source, 0, 0, canvas.width, canvas.height)
  const result = decode(context.getImageData(0, 0, canvas.width, canvas.height).data, canvas.width, canvas.height)
  return result ? inviteNumber(result.data) : ''
}

export function Scan({ onFound }: { onFound: (code: string) => void }) {
  const [camera, setCamera] = useState(false)
  const [reading, setReading] = useState(false)
  const [error, setError] = useState('')
  const video = useRef<HTMLVideoElement>(null)
  const active = useRef(true)
  const found = useRef(onFound)
  found.current = onFound
  useEffect(() => {
    active.current = true
    return () => { active.current = false }
  }, [])

  async function fromFile(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0]
    event.target.value = ''
    if (!file) return
    setCamera(false)
    if (!['image/png', 'image/jpeg', 'image/webp'].includes(file.type) || file.size > 10 * 1024 * 1024) {
      return setError('请选择不超过 10 MiB 的 PNG、JPEG 或 WebP 图片。')
    }
    setReading(true)
    setError('')
    const url = URL.createObjectURL(file)
    try {
      const image = new Image()
      image.src = url
      const [{ default: decode }] = await Promise.all([import('jsqr'), image.decode()])
      const code = readImage(image, image.naturalWidth, image.naturalHeight, decode)
      if (!active.current) return
      if (code) found.current(code)
      else setError('未识别到有效的课程二维码，请换张图片或输入邀请码。')
    } catch { setError('无法读取这张图片，请直接输入邀请码。') }
    finally {
      URL.revokeObjectURL(url)
      setReading(false)
    }
  }

  useEffect(() => {
    if (!camera) return
    let stopped = false
    let stream: MediaStream | undefined
    let timer: number
    function stop() {
      stopped = true
      clearInterval(timer)
      stream?.getTracks().forEach(track => track.stop())
      if (video.current) video.current.srcObject = null
    }
    async function start() {
      stream = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' }, audio: false })
      if (stopped || !video.current) return stop()
      video.current.srcObject = stream
      await video.current.play()
      const { default: decode } = await import('jsqr')
      if (stopped) return
      timer = window.setInterval(() => {
        const player = video.current
        if (!player || player.readyState < 2) return
        const code = readImage(player, player.videoWidth, player.videoHeight, decode)
        if (code) {
          stop()
          setCamera(false)
          found.current(code)
        }
      }, 300)
    }
    void start().catch(() => {
      if (stopped) return
      stop()
      setCamera(false)
      setError('无法启用相机。可选择二维码图片，或直接输入邀请码。')
    })
    const hide = () => { if (document.hidden) setCamera(false) }
    document.addEventListener('visibilitychange', hide)
    return () => { document.removeEventListener('visibilitychange', hide); stop() }
  }, [camera])

  return (
    <div className="course-scanner">
      {camera && <video playsInline muted ref={video} aria-label="识别课程二维码" />}
      <div className="tools">
        <button className="link" type="button" disabled={reading} onClick={() => { setError(''); setCamera(!camera) }}>
          {camera ? <><Square />停止扫码</> : <><Camera />相机扫码</>}
        </button>
        <label className="link scan-file">
          <ImagePlus />{reading ? '识别中…' : '选择二维码图片'}
          <input type="file" aria-label="选择二维码图片" accept="image/png,image/jpeg,image/webp" disabled={reading} onChange={fromFile} />
        </label>
      </div>
      <small>图片仅在当前设备识别。</small>
      <Problem message={error} />
    </div>
  )
}
