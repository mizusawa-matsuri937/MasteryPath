import { useState, type FormEvent } from 'react'
import { ArrowUpRight, BookOpen, FileUp, FolderClosed, FolderOpen, LibraryBig, Plus, RefreshCw, Trash2 } from 'lucide-react'
import { key, send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { Confirm, IconButton, Loading, Modal, Problem } from '../components/ui'
import { libraryHref, pathHref, type Library, type List, type Material } from '../model'
import { useWorkspace } from '../workspace'
import { Documents } from './Documents'

export function LibraryPage({ id }: { id: string }) {
  const { libraries, newLibrary } = useWorkspace()
  const selected = id ? libraries.find(item => item.id === id) : libraries[0]
  return (
    <div className="content libraries">
      <div className="page-heading">
        <div><h1>资料库</h1><p>收好讲义与笔记，按路径关联，随时核对原文。</p></div>
        {!!libraries.length && <button className="btn" onClick={() => newLibrary()}><Plus />新建资料库</button>}
      </div>
      {!libraries.length ? (
        <section className="map-start">
          <span className="symbol"><LibraryBig /></span>
          <h2>新建第一个资料库</h2>
          <p>可以按学科分类，例如“操作系统讲义”。支持 PDF、Markdown 和 TXT。</p>
          <button className="btn primary" onClick={() => newLibrary()}><Plus />新建资料库</button>
        </section>
      ) : (
        <div className="library-layout">
          <nav className="library-nav" aria-label="选择资料库">
            <h3>我的资料库 <small>{libraries.length}</small></h3>
            {libraries.map(item => <a key={item.id} href={libraryHref(item.id)}
              aria-current={selected?.id === item.id ? 'page' : undefined}>
              {selected?.id === item.id ? <FolderOpen /> : <FolderClosed />}
              <span>{item.name}</span>
            </a>)}
          </nav>
          {selected ? <LibraryDetail key={selected.id} library={selected} />
            : <div><p>资料库不存在或已失效。</p><a className="link" href="#/libraries">返回资料库</a></div>}
        </div>
      )}
    </div>
  )
}

export function LibraryDetail({ library }: { library: Library }) {
  const { paths, newPath, removeLibrary, notify } = useWorkspace()
  const [deleting, setDeleting] = useState(false)
  const { value, error, loading, reload } = useResource<List<Material>>('/libraries/' + key(library.id) + '/documents')
  const linked = paths.filter(path => path.libraryIds.includes(library.id))
  const action = useAction()

  const remove = () => action.run(async () => {
    await send('/libraries/' + key(library.id), undefined, 'DELETE')
    removeLibrary(library.id)
    setDeleting(false)
    location.hash = '#/libraries'
    notify('已删除资料库')
  })
  return (
    <section className="library-detail">
      <div className="section-heading">
        <h2>{library.name}</h2>
        <div className="tools">
          <IconButton label="刷新资料状态" disabled={loading} onClick={reload}><RefreshCw /></IconButton>
          {!library.courseId && <IconButton label="删除资料库" onClick={() => { action.setError(''); setDeleting(true) }}><Trash2 /></IconButton>}
        </div>
      </div>
      {library.courseId ? <p className="course-library-mode muted">{library.canManage ? '本班成员可读，只有任课教师可维护。' : '仅供本班成员查阅。'}</p> :
        <div className="library-links">
        {linked.length ? <>
          <small>已关联</small>
          {linked.map(path => <a key={path.id} href={pathHref(path.id)} className="link">
            <BookOpen /><span className="truncate">{path.topic}</span><ArrowUpRight />
          </a>)}
        </> : <>
          <small>尚未关联路径</small>
          {paths.length ? <a className="link" href="#/">前往学习路径关联<ArrowUpRight /></a>
            : <button className="link" onClick={() => newPath(library.id)}>用这个库创建路径<ArrowUpRight /></button>}
        </>}
      </div>}
      {loading && <Loading />}
      <Problem message={error} retry={reload} />
      <Documents key={library.id} library={library} items={value?.items} reload={reload} />
      {deleting && <Confirm title="删除资料库？" submit="删除资料库" error={action.error} busy={action.busy}
        onClose={() => setDeleting(false)} onConfirm={remove}>
        删除“{library.name}”会一并删除其中的原件和版本，无法撤销。已有路径、课程或历史引用关联的库不能删除。
      </Confirm>}
    </section>
  )
}

export function NewLibraryDialog({ onClose, onCreated, courseId }: {
  onClose: () => void; onCreated?: (library: Library) => void; courseId?: string
}) {
  const { updateLibrary, notify } = useWorkspace()
  const { busy, run, error, setError } = useAction()
  const [name, setName] = useState('')
  function submit(event: FormEvent) {
    event.preventDefault()
    if (!name.trim()) return setError('请填写资料库名称。')
    void run(async () => {
      const path = courseId ? '/courses/' + key(courseId) + '/libraries' : '/libraries'
      const created = await send<Library>(path, { name: name.trim() })
      if (!courseId) updateLibrary(created)
      onClose()
      if (onCreated) onCreated(created)
      else {
        location.hash = libraryHref(created.id)
        notify('资料库已创建')
      }
    })
  }
  return (
    <Modal title={courseId ? '新建课程资料库' : '新建资料库'} onClose={onClose} busy={busy}>
      <form onSubmit={submit}>
        <div className="modal-body">
          <label className="field"><span>资料库名称</span>
            <input type="text" className="input" data-initial aria-required="true" aria-label="资料库名称" maxLength={120}
              value={name} onChange={e => setName(e.target.value)} placeholder="例如，操作系统讲义" disabled={busy} />
            <small>{courseId ? '课程资料库仅本班成员可读。' : '个人资料库仅自己可见，可关联多条学习路径。'}</small>
          </label>
          <Problem message={error} />
        </div>
        <div className="modal-footer">
          <button className="btn" type="button" disabled={busy} onClick={onClose}>取消</button>
          <button className="btn primary" type="submit" disabled={busy}><FileUp />{busy ? '创建中…' : '创建资料库'}</button>
        </div>
      </form>
    </Modal>
  )
}
