import { useEffect, useState } from 'react'
import { Download, FileText, Search } from 'lucide-react'
import { apiUrl, key } from '../api'
import { useResource } from '../components/hooks'
import { Loading, Modal, Problem } from '../components/ui'
import type { Chunk, Hit, List, Version } from '../model'

export function position(chunk: Pick<Chunk, 'page' | 'paragraph' | 'endParagraph'>) {
  if (chunk.page) return '第 ' + chunk.page + ' 页'
  if (chunk.paragraph) return '第 ' + chunk.paragraph +
    (chunk.endParagraph && chunk.endParagraph !== chunk.paragraph ? '–' + chunk.endParagraph : '') + ' 段'
  return '原文片段'
}

export function versionName(version: Version) {
  const number = version.versionNumber ?? version.versionId
  return '版本 ' + number
}

export function Original({ version, page }: { version: Version; page?: number | null }) {
  const address = apiUrl('/versions/' + key(version.versionId) + '/original')
  return (
    <a className="link" href={address + (page ? '#page=' + page : '')} target="_blank" rel="noreferrer">
      <Download />查看原件
    </a>
  )
}

export function SourceDialog({ hit, libraryName, onClose, onUnavailable }: {
  hit: Hit; libraryName?: string; onClose: () => void; onUnavailable: () => void
}) {
  const version = useResource<Version>('/documents/' + key(hit.documentId) + '/versions/' + key(hit.versionId))
  const chunk = useResource<Chunk>('/versions/' + key(hit.versionId) + '/chunks/' + key(hit.chunkId))
  const unavailable = !!(version.error || chunk.error)
  useEffect(() => { if (unavailable) onUnavailable() }, [unavailable, onUnavailable])
  return (
    <Modal title="原文定位" onClose={onClose} size="medium">
      <div className="modal-body">
        {unavailable ? <Problem message="来源不可用。请确认访问权限或重新检索。" />
          : version.value && chunk.value ? <>
            <h3 className="source-title">{libraryName} · {version.value.name}</h3>
            <p className="version-info">{versionName(version.value)} · {position(chunk.value)}
              {version.value.status === 'ARCHIVED' && ' · 历史版本'}</p>
            <div className="excerpt">{chunk.value.text}</div>
            <Original version={version.value} page={chunk.value.page} />
          </> : <Loading />}
      </div>
    </Modal>
  )
}

export function TextPreview({ version }: { version: Version }) {
  const { value, loading, error, reload } = useResource<List<Chunk>>('/versions/' + key(version.versionId) + '/chunks')
  const [query, setQuery] = useState('')
  if (loading) return <Loading>正在读取原文…</Loading>
  if (error || !value) return <Problem message="来源不可用。请确认原件和访问权限。" retry={reload} />
  const normalized = query.trim().toLowerCase()
  const matches = value.items.filter(chunk =>
    chunk.text.toLowerCase().includes(normalized) || position(chunk).includes(normalized))
  return (
    <section className="preview">
      <div className="preview-heading">
        <h3><FileText />原文片段</h3>
        <Original version={version} />
      </div>
      <label className="input-icon">
        <Search />
        <input className="input" type="search" placeholder="在本版本中查找文字、页或段落" aria-label="在本版本中查找"
          value={query} onChange={e => setQuery(e.target.value)} />
      </label>
      <small>{matches.length} 个片段</small>
      {matches.map(chunk => <article key={chunk.chunkId}>
        <h4>{position(chunk)}</h4>
        <div className="excerpt">{chunk.text}</div>
      </article>)}
    </section>
  )
}
