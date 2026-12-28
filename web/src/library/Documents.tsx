import { useState, type FormEvent } from 'react'
import { Archive, Check, File, FileText, FileUp, History, RefreshCw, Replace, ScanLine, Upload } from 'lucide-react'
import { key, send } from '../api'
import { useAction, useLeaveGuard, useResource } from '../components/hooks'
import { Confirm, IconButton, Loading, Modal, Problem } from '../components/ui'
import { formatDate, type Library, type List, type Material, type Version, type VersionStatus } from '../model'
import { useWorkspace } from '../workspace'
import { TextPreview, versionName } from './Sources'

const statuses: Record<VersionStatus, string> = {
  READY: '已生效', PROCESSING: '处理中', NEEDS_OCR: '待确认识别', PENDING_INDEX: '待建索引',
  ARCHIVED: '历史版本', SUPERSEDED: '已作废', FAILED: '处理失败',
}
const recovery: Partial<Record<VersionStatus, string>> = {
  NEEDS_OCR: '确认识别', PENDING_INDEX: '补建索引', FAILED: '重试处理', PROCESSING: '重试处理',
}
const statusText: Partial<Record<VersionStatus, string>> = {
  NEEDS_OCR: '检测到扫描页，确认后才能进行文字识别。',
  PENDING_INDEX: '已保存正文，服务恢复后可补建索引。',
  FAILED: '无法读取内容，请检查文件后重传。',
  PROCESSING: '请先刷新，处理中断时可重试。',
}

function Status({ value }: { value: VersionStatus }) {
  const color = value === 'READY' ? 'green' : value === 'FAILED' ? 'red'
    : value === 'ARCHIVED' || value === 'SUPERSEDED' ? '' : 'orange'
  return <span className={'tag ' + color}>{statuses[value]}</span>
}

type Options =
  | { mode: 'upload'; target?: Material }
  | { mode: 'versions' | 'archive'; target: Material }
  | { mode: 'retry'; target: Material; candidate: Version }

export function Documents({ library, items, reload }: { library: Library; items?: Material[]; reload: () => void }) {
  const { notify } = useWorkspace()
  const writable = library.courseId ? library.canManage === true : library.canManage !== false
  const [operation, setOperation] = useState<Options>()
  const action = useAction()
  function open(operation: Options) {
    action.setError('')
    setOperation(operation)
  }
  function close() { setOperation(undefined) }
  function updated(version: Version) {
    reload()
    close()
    if (version.status === 'READY') notify('已完成索引，新版本已生效')
    else notify(statuses[version.status], version.status === 'FAILED' ? 'error' : 'info')
  }
  return (
    <>
      {items && <>
        <div className="document-heading">
          <h3>{items.length} 份资料</h3>
          {writable && <button className="btn primary" onClick={() => open({ mode: 'upload' })}><Upload />上传资料</button>}
        </div>
        {!items.length && !writable && <p className="muted">教师尚未上传资料。</p>}
        {!items.length && writable && <button className="empty-library" onClick={() => open({ mode: 'upload' })}>
          <FileUp /><strong>选择第一份资料</strong><span>PDF、Markdown 或 TXT，单个文件不超过 20 MiB</span>
        </button>}
        <div className="document-list">
          {items.map(doc => (
            <article className="document" key={doc.documentId}>
              <div className="document-row">
                <span className="symbol"><FileText /></span>
                <div className="document-name">
                  <button type="button" onClick={() => open({ mode: 'versions', target: doc })}>{doc.name}</button>
                  {doc.activeVersionId
                    ? <span className="active-version"><Check />版本 {doc.activeVersionNumber ?? doc.activeVersionId} 已生效</span>
                    : <small>{doc.candidate ? '暂无生效版本' : '已下架'}</small>}
                </div>
                <div className="tools">
                  <button className="btn compact" onClick={() => open({ mode: 'versions', target: doc })}><History />版本记录</button>
                  {writable && <button className="btn compact" onClick={() => open({ mode: 'upload', target: doc })}><Replace />替换</button>}
                  {writable && (doc.activeVersionId || doc.candidate) &&
                    <IconButton label={'下架 ' + doc.name} onClick={() => open({ mode: 'archive', target: doc })}><Archive /></IconButton>}
                </div>
              </div>
              {writable && doc.candidate && doc.candidate.versionId !== doc.activeVersionId &&
                <div className="candidate">
                  <Status value={doc.candidate.status} />
                  <div>
                    <strong>{doc.candidate.name || doc.name} · {versionName(doc.candidate)}</strong>
                    <p>{doc.candidate.message || statusText[doc.candidate.status]}{doc.activeVersionId && ' 当前版本仍可用。'}</p>
                  </div>
                  {recovery[doc.candidate.status] &&
                    <button className="link" onClick={() => open({ mode: 'retry', target: doc, candidate: doc.candidate! })}>
                      {doc.candidate.status === 'NEEDS_OCR' ? <ScanLine /> : <RefreshCw />}{recovery[doc.candidate.status]}
                    </button>}
                </div>}
            </article>
          ))}
        </div>
      </>}
      {writable && operation?.mode === 'upload' &&
        <UploadForm library={library} target={operation.target} onClose={close} onUploaded={updated} />}
      {operation?.mode === 'versions' && <HistoryDialog document={operation.target} onClose={close} />}
      {writable && operation?.mode === 'archive' && (
        <Confirm title="下架这份资料？" submit="确认下架" error={action.error} busy={action.busy} onClose={close}
          onConfirm={() => action.run(async () => {
            await send('/documents/' + key(operation.target.documentId) + '/archive')
            reload()
            close()
            notify('已下架，历史版本仍可回查')
          })}>
          “{operation.target.name}”将退出检索，待处理的版本会作废。已使用的历史引用仍按权限保留。
        </Confirm>
      )}
      {writable && operation?.mode === 'retry' && (
        <Confirm title={recovery[operation.candidate.status] || '重试'} submit={operation.candidate.status === 'NEEDS_OCR' ? '允许识别' : '确认重试'}
          error={action.error} busy={action.busy} danger={false} onClose={close}
          onConfirm={() => action.run(async () => {
            updated(await send<Version>('/versions/' + key(operation.candidate.versionId) + '/retry',
              { allowOcr: operation.candidate.status === 'NEEDS_OCR' }))
          })}>
          {operation.candidate.status === 'NEEDS_OCR'
            ? '识别扫描页可能使用云端 OCR。请确认你有权处理这份文件，且扫描页不含个人信息。'
            : '将重新处理“' + (operation.candidate.name || operation.target.name) + '”的' +
              versionName(operation.candidate) + '。只有处理完成才会切换生效版本。'}
        </Confirm>
      )}
    </>
  )
}

function UploadForm({ library, target, onClose, onUploaded }: {
  library: Library; target?: Material; onClose: () => void; onUploaded: (version: Version) => void
}) {
  const [file, setFile] = useState<File>()
  const { error, setError, run, busy } = useAction()
  useLeaveGuard(busy)
  function choose(item: File | undefined) {
    if (!item) return
    setFile(item)
    if (!/\.(pdf|txt|md|markdown)$/i.test(item.name)) return setError('请选择 PDF、TXT 或 Markdown 文件。')
    if (!item.size) return setError('文件为空，请选择有内容的资料。')
    if (item.size > 20 * 1024 * 1024) return setError('文件超过 20 MiB，请拆分后上传。')
    setError('')
  }
  function upload(event: FormEvent) {
    event.preventDefault()
    if (!file) return setError('请先选择文件。')
    const data = new FormData()
    data.append('file', file)
    if (target) data.append('documentId', target.documentId)
    void run(async () => {
      onUploaded(await send<Version>('/libraries/' + key(library.id) + '/documents', data))
    })
  }
  const valid = file && /\.(pdf|txt|md|markdown)$/i.test(file.name) && file.size > 0 && file.size <= 20 * 1024 * 1024
  return (
    <Modal title={target ? '替换资料' : '上传资料'} onClose={onClose} busy={busy}>
      <form onSubmit={upload}>
        <div className="modal-body">
          <p className="explain">
            {target ? '替换“' + target.name + '”。完成索引后才会切换，旧引用保留原版本。'
              : '上传到“' + library.name + '”。同名文件会分别保存。'}
          </p>
          <label className="file-select" onDragOver={e => e.preventDefault()}
            onDrop={e => { e.preventDefault(); if (!busy) choose(e.dataTransfer.files[0]) }}>
            <input type="file" data-initial aria-label="选择文件" accept=".pdf,.txt,.md,.markdown"
              onChange={e => choose(e.target.files?.[0])} disabled={busy} />
            {file ? <File /> : <FileUp />}
            <strong>{file ? file.name : '点击选择，或拖入文件'}</strong>
            <small>{file ? Math.ceil(file.size / 1024) + ' KB · 点击重新选择' : 'PDF、TXT 或 Markdown，最大 20 MiB'}</small>
          </label>
          {busy && <Loading>正在上传并解析，请不要关闭窗口…</Loading>}
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button type="button" className="btn" onClick={onClose} disabled={busy}>取消</button>
          <button type="submit" className="btn primary" disabled={!valid || busy}>
            <Upload />{busy ? '处理中…' : target ? '上传新版本' : '确认上传'}
          </button>
        </div>
      </form>
    </Modal>
  )
}

function HistoryDialog({ document, onClose }: { document: Material; onClose: () => void }) {
  const { value, error, loading, reload } = useResource<List<Version>>('/documents/' + key(document.documentId) + '/versions')
  const [selected, setSelected] = useState<string>()
  const current = value?.items.find(v => v.versionId === (selected ?? document.activeVersionId)) ?? value?.items[0]
  return (
    <Modal title="版本记录" onClose={onClose} size="wide">
      <div className="modal-body">
        {loading && <Loading />}
        <Problem message={error} retry={reload} />
        {current && value && <div className="version-layout">
          <div className="version-tabs">
            {value.items.map(v => (
              <button key={v.versionId} onClick={() => setSelected(v.versionId)} aria-pressed={current.versionId === v.versionId}>
                <span>{versionName(v)} <Status value={v.status} /></span>
                <strong>{v.name}</strong>
                <small>{formatDate(v.createdAt)}</small>
              </button>
            ))}
          </div>
          {['READY', 'ARCHIVED'].includes(current.status)
            ? <TextPreview version={current} key={current.versionId} />
            : <p className="explain">{current.message || statusText[current.status] || '此版本未生效，无法查看原文。'}</p>}
        </div>}
      </div>
    </Modal>
  )
}
