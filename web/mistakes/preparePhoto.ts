import { ApiError } from '../src/api'

export const maxImageBytes = 2_000_000
const invalid = () => new ApiError(422, 'INVALID_IMAGE', '无法读取题图，请选择清晰的 JPEG 或 PNG，也可以直接手动录入。')

function jpeg(canvas: HTMLCanvasElement, quality: number) {
  return new Promise<Blob>((resolve, reject) =>
    canvas.toBlob(blob => blob ? resolve(blob) : reject(invalid()), 'image/jpeg', quality))
}

// Keep the original File for local comparison. Only the selected, size-checked copy is sent.
export async function preparePhoto(file: File): Promise<Blob> {
  if (!file.size || !['image/png', 'image/jpeg'].includes(file.type)) throw invalid()
  if (file.size <= maxImageBytes) return file
  const local = URL.createObjectURL(file)
  const canvas = document.createElement('canvas')
  try {
    const image = new Image()
    image.src = local
    await image.decode()
    if (!image.naturalWidth || !image.naturalHeight) throw invalid()
    const ctx = canvas.getContext('2d')
    if (!ctx) throw invalid()
    let ratio = Math.min(1, 3000 / Math.max(image.naturalWidth, image.naturalHeight))
    for (const quality of [.93, .87, .84, .8, .8, .8]) {
      canvas.width = Math.max(1, Math.round(image.naturalWidth * ratio))
      canvas.height = Math.max(1, Math.round(image.naturalHeight * ratio))
      ctx.fillStyle = '#fff'
      ctx.fillRect(0, 0, canvas.width, canvas.height)
      ctx.drawImage(image, 0, 0, canvas.width, canvas.height)
      const result = await jpeg(canvas, quality)
      if (result.size > 0 && result.size <= maxImageBytes) return result
      ratio *= .8
    }
    throw new ApiError(413, 'IMAGE_TOO_LARGE', '题图仍超过 2 MB，请裁剪到题目区域后重试。')
  } catch (error) {
    throw error instanceof ApiError ? error : invalid()
  } finally {
    canvas.width = canvas.height = 0
    URL.revokeObjectURL(local)
  }
}
