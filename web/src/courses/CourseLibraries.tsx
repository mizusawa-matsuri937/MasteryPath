import { useState, type FormEvent } from 'react'
import { ChevronRight, FolderClosed, FolderOpen, LibraryBig, Plus, Search } from 'lucide-react'
import { key, send } from '../api'
import { useAction, useResource } from '../components/hooks'
import { Loading, Problem } from '../components/ui'
import { LibraryDetail, NewLibraryDialog } from '../library/LibraryPage'
import { position, SourceDialog } from '../library/Sources'
import type { Hit, Library, List, SearchResult } from '../model'
import { courseHref, coursePath, type Course } from './model'

export function CourseLibraries({ course, id }: { course: Course; id?: string }) {
  const [creating, setCreating] = useState(false)
  const { value, error, loading, reload } = useResource<List<Library>>(coursePath(course.id) + '/libraries')
  const libraries = (value?.items || []).filter(item => item.courseId === course.id)
  const chosen = id ? libraries.find(item => item.id === id) : libraries[0]
  const teacher = course.role === 'TEACHER'
  const href = (item: Library) => courseHref(course.id, 'libraries') + '/' + key(item.id)
  return (
    <section className="course-libraries">
      <div className="section-heading">
        <h2><LibraryBig />课程资料库</h2>
        {teacher && <button className="btn" onClick={() => setCreating(true)}><Plus />新建课程资料库</button>}
      </div>
      <Problem message={error} retry={reload} />
      {loading && <Loading />}
      {value && (libraries.length ? <>
        <SearchCourse course={course} libraries={libraries} />
        <div className="library-layout">
          <nav className="library-nav" aria-label="选择课程资料库">
            <h3>本班资料库 <small>{libraries.length}</small></h3>
            {libraries.map(item => <a key={item.id} href={href(item)}
              aria-current={item.id === chosen?.id ? 'page' : undefined}>
              {item.id === chosen?.id ? <FolderOpen /> : <FolderClosed />}{item.name}
            </a>)}
          </nav>
          {chosen ? <LibraryDetail key={chosen.id} library={{ ...chosen, canManage: teacher && !!chosen.canManage }} />
            : <div>课程资料库不存在或不可访问。<a className="link" href={courseHref(course.id, 'libraries')}>重新选择</a></div>}
        </div>
      </> : <div className="empty-course"><span className="symbol"><LibraryBig /></span>
        <h3>暂无课程资料</h3>
        <p>{teacher ? '新建课程资料库，再上传允许班级成员查阅的讲义。' : '任课教师创建资料库后，本班成员可在此查看。'}</p>
      </div>)}
      {teacher && creating && <NewLibraryDialog courseId={course.id} onClose={() => setCreating(false)} onCreated={item => {
        reload()
        location.hash = href(item)
      }} />}
    </section>
  )
}

function SearchCourse({ course, libraries }: { course: Course; libraries: Library[] }) {
  const [query, setQuery] = useState('')
  const [result, setResult] = useState<SearchResult>()
  const [hit, setHit] = useState<Hit>()
  const { busy, run, error, setError } = useAction()
  function search(event: FormEvent) {
    event.preventDefault()
    setResult(undefined)
    if (!query.trim()) return setError('请填写检索内容。')
    void run(async () => {
      setResult(await send<SearchResult>(coursePath(course.id) + '/search', { query: query.trim() }))
    })
  }
  const name = (item: Hit) => libraries.find(lib => lib.id === item.libraryId)?.name
  return (
    <section className="search-course">
      <form onSubmit={search} className="query">
        <input type="search" className="input" value={query} disabled={busy} maxLength={2000} aria-label="检索课程资料"
          placeholder="搜索本班资料中的关键词" onChange={e => { setQuery(e.target.value); setResult(undefined); setError('') }} />
        <button type="submit" className="btn primary" disabled={busy}><Search />{busy ? '正在检索…' : '检索'}</button>
      </form>
      <Problem message={error} />
      {result && <div className="search-results" role="status">
        <small>{result.method === 'KEYWORD' ? '已改用关键词检索' : '向量检索'} · {result.hits.length} 个片段</small>
        {!result.hits.length && <p>本班资料库未找到相关内容，请尝试其他关键词。</p>}
        {result.hits.filter(item => name(item)).map(item => <button key={item.chunkId} onClick={() => setHit(item)}>
          <span>{name(item)} · {position(item)}<ChevronRight /></span>
          <span>{item.text}</span>
        </button>)}
      </div>}
      {hit && <SourceDialog hit={hit} libraryName={name(hit)} onClose={() => setHit(undefined)} onUnavailable={() => setResult(undefined)} />}
    </section>
  )
}
