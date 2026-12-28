const { api, problem } = require('../../components/study-kit/page')
const LIMIT = 2000000

function call(host, method, params) {
  return new Promise((resolve, reject) => host[method](Object.assign({}, params, { success: resolve, fail: reject })))
}
async function size(path) {
  const info = await call(wx.getFileSystemManager(), 'getFileInfo', { filePath: path })
  return info.size
}
async function fits(path) {
  const bytes = await size(path)
  return bytes > 0 && bytes <= LIMIT
}

// wx.compressImage on iOS supports JPEG only. Redraw oversized PNG/HEIC and
// large camera images to bounded dimensions locally, before asking to upload.
async function canvasJPEG(page, original, info) {
  const canvas = await new Promise(resolve => {
    wx.createSelectorQuery().in(page).select('#photoCanvas').fields({ node: true }).exec(rows => {
      resolve(rows[0] && rows[0].node)
    })
  })
  if (!canvas || !info.width || !info.height) return null
  const image = canvas.createImage()
  await new Promise((resolve, reject) => {
    image.onload = resolve
    image.onerror = reject
    image.src = original
  })
  try {
    for (const edge of [2048, 1440, 960]) {
      const scale = Math.min(1, edge / Math.max(info.width, info.height))
      canvas.width = Math.max(1, Math.round(info.width * scale))
      canvas.height = Math.max(1, Math.round(info.height * scale))
      const context = canvas.getContext('2d')
      context.fillStyle = '#ffffff'
      context.fillRect(0, 0, canvas.width, canvas.height)
      context.drawImage(image, 0, 0, canvas.width, canvas.height)
      const output = await call(wx, 'canvasToTempFilePath', { canvas, fileType: 'jpg', quality: 0.82 })
      if (await fits(output.tempFilePath)) return output.tempFilePath
    }
    return null
  } finally {
    canvas.width = canvas.height = 1
  }
}

async function prepare(page, path) {
  const info = await call(wx, 'getImageInfo', { src: path })
  const format = String(info.type || '').toLowerCase()
  const downscale = info.width * info.height > 16000000
  if (!downscale && ['jpg', 'jpeg', 'png'].includes(format) && await fits(path)) return path
  if (!downscale && ['jpg', 'jpeg'].includes(format) && wx.compressImage) {
    for (const quality of [76, 48]) {
      try {
        const result = await call(wx, 'compressImage', { src: path, quality })
        if (await fits(result.tempFilePath)) return result.tempFilePath
      } catch (_) { break }
    }
  }
  const file = await canvasJPEG(page, path, info)
  if (!file) throw problem('图片过大，请重新拍摄或手动录入。')
  return file
}

function pick(source, success, failure) {
  const params = { count: 1, sourceType: [source], sizeType: ['original'], fail: failure }
  if (wx.chooseMedia) wx.chooseMedia({ ...params, mediaType: ['image'], success: r => success(r.tempFiles[0].tempFilePath) })
  else wx.chooseImage({ ...params, success: r => success(r.tempFilePaths[0]) })
}

async function recognize(scopeId, path, live, late) {
  let expired = false
  let timer
  // The five-second deadline starts at confirmation, including the final local size check.
  const limit = new Promise(resolve => {
    timer = setTimeout(() => {
      expired = true
      resolve({ code: 'OCR_TIMEOUT', text: '', notice: '识别超过 5 秒，请对照原图手动填写。' })
    }, 5000)
  })
  const response = fits(path).then(valid => {
    if (!valid) throw problem('上传前检查未通过，请重选 2 MB 以内的图片。')
    // Session can change while the local file system is reading metadata.
    if (expired || !live()) throw problem('页面已切换或识别已超时，照片未上传。')
    return api.upload('/mistakes/ocr', path, { scopeId })
  }).then(value => {
    // Late receipts restore attachments only, never overwrite typed corrections.
    if (expired) late(value.imageId)
    return value
  })
  try { return await Promise.race([response, limit]) }
  finally { clearTimeout(timer) }
}

module.exports = { prepare, pick, recognize, LIMIT }
