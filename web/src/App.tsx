import { lazy, Suspense, useEffect, useRef, useState } from 'react'
import {
  AlertCircle, ArrowUpRight, Bell, CalendarClock, GraduationCap, ShieldCheck, CheckCircle2, Flag, Info, ChevronRight, CircleHelp, House, LibraryBig, Map as MapIcon, PanelLeft,
  Plus, Search, UserRound, X,
} from 'lucide-react'
import { directory, errorText, key, request } from './api'
import { IconButton, Loading, Modal, Problem } from './components/ui'
import { LibraryPage, NewLibraryDialog } from './library/LibraryPage'
import { libraryHref, pathHref, studyTabs, type Library, type List, type Path } from './model'
import { PathPage } from './paths/PathPage'
import { Home, NewPath } from './paths/Home'
import { WorkspaceContext, useWorkspace, type WorkspaceData } from './workspace'

import { useResource } from './components/hooks'
import { StudyPage } from './study/StudyPage'
import { ReviewPage } from './study/Reviews'
import { FlagPage } from './study/Flags'
import type { Review } from './study/types'
import './study/study.css'
import { AccountPage, SignIn } from './identity/Account'
import { SessionBoundary, useAccount } from './identity/session'
import { route, features } from './routes'

const AdminPage = lazy(() => import('./admin').then(module => ({ default: module.AdminPage })))
const CoursePage = lazy(() => import('./courses/CoursePage').then(module => ({ default: module.CoursePage })))

function upsert<T extends { id: string }>(values: T[], value: T) {
  return values.some(v => v.id === value.id)
    ? values.map(v => v.id === value.id ? value : v)
    : [value, ...values]
}

export function App() {
  return <SessionBoundary>{initial => <Workspace initial={initial} />}</SessionBoundary>
}

function Workspace({ initial }: { initial: WorkspaceData }) {
  const [data, setData] = useState(initial)
  const { me, messages } = useAccount()
  const user = me.account
  const unread = messages.filter(item => !item.readAt).length
  const [pathForm, setPathForm] = useState<{ libraryId?: string }>()
  const [libraryForm, setLibraryForm] = useState<{ onCreated?: (item: Library) => void }>()
  const [notice, setNotice] = useState<{ message: string; tone: 'success' | 'info' | 'error'; hash: string }>()
  const NoticeIcon = notice?.tone === 'error' ? AlertCircle : notice?.tone === 'info' ? Info : CheckCircle2
  const menuButton = useRef<HTMLDivElement>(null)
  const sidebar = useRef<HTMLElement>(null)
  const [screen, setRoute] = useState(() => route())
  const { page, id, section: pointId, tab } = screen
  const feature = features.find(item => page === item.page)
  const [lookup, setLookup] = useState<{ error?: string }>()
  const [collapsed, setCollapsed] = useState(false)
  const [openMobile, setOpenMobile] = useState(false)
  const reviews = useResource<List<Review>>(data ? '/reviews' : null)
  const reloading = useRef(new Map<string, AbortController>())
  function refreshStudy(scopeId: string) {
    reviews.reload()
    if (!data?.paths.some(p => p.id === scopeId)) return
    reloading.current.get(scopeId)?.abort()
    const controller = new AbortController()
    reloading.current.set(scopeId, controller)
    request<Path>('/paths/' + key(scopeId), { signal: controller.signal }).then(fresh => {
      if (controller.signal.aborted || fresh.id !== scopeId) return
      setData(before => {
        const existing = before?.paths.find(p => p.id === scopeId)
        return before && existing && existing.revision <= fresh.revision && before.session.learnerId === data.session.learnerId
          ? { ...before, paths: upsert(before.paths, fresh) } : before
      })
    }).catch(() => {
      if (!controller.signal.aborted) setNotice({ hash: location.hash, tone: 'info', message: '进度未能同步，请刷新页面' })
    }).finally(() => {
      if (reloading.current.get(scopeId) === controller) reloading.current.delete(scopeId)
    })
  }
  const [popup, setPopup] = useState<'search' | 'help'>()

  useEffect(() => {
    const changed = () => {
      setRoute(route())
      setLookup(undefined)
      setNotice(previous => previous?.hash === location.hash ? previous : undefined)
      setPopup(undefined)
      setOpenMobile(false)
      setPathForm(undefined)
      setLibraryForm(undefined)
      window.scrollTo(0, 0)
      document.querySelector<HTMLElement>('main')?.focus()
    }
    const shortcut = (e: KeyboardEvent) => {
      if (e.key === 'Escape' && !document.querySelector('dialog[open]')) setOpenMobile(false)
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && !document.querySelector('dialog[open]')) {
        e.preventDefault()
        setPopup('search')
      }
    }
    window.addEventListener('hashchange', changed)
    window.addEventListener('keydown', shortcut)
    return () => {
      window.removeEventListener('hashchange', changed)
      window.removeEventListener('keydown', shortcut)
    }
  }, [])

  useEffect(() => {
    if (!openMobile) return
    const wide = window.matchMedia('(min-width: 801px)')
    const dismiss = () => { if (wide.matches) setOpenMobile(false) }
    sidebar.current?.querySelector<HTMLElement>('nav a[aria-current], button.quick')?.focus()
    wide.addEventListener('change', dismiss)
    return () => {
      wide.removeEventListener('change', dismiss)
      menuButton.current?.querySelector('button')?.focus()
    }
  }, [openMobile])

  useEffect(() => {
    if (!notice) return
    const timer = window.setTimeout(() => setNotice(undefined), 3000)
    return () => clearTimeout(timer)
  }, [notice])

  useEffect(() => {
    const pending = reloading.current
    return () => {
      pending.forEach(controller => controller.abort())
      pending.clear()
    }
  }, [data?.session.learnerId])

  useEffect(() => {
    if (page === 'reviews') reviews.reload()
    const refresh = () => { if (document.visibilityState === 'visible') reviews.reload() }
    window.addEventListener('focus', refresh)
    return () => window.removeEventListener('focus', refresh)
  }, [page, reviews.reload])

  const path = data?.paths.find(p => p.id === id)
  const unknown = !!data && !!id && (((page === 'paths' || page === 'learn') && !path)
    || (page === 'libraries' && !data.libraries.some(lib => lib.id === id)))
  // Another tab may have created a path or library after bootstrap.
  useEffect(() => {
    if (!unknown || lookup) return
    const controller = new AbortController()
    directory(controller.signal).then(values => {
      if (controller.signal.aborted) return
      setLookup({})
      setData(current => current && current === data ? { ...current, ...values } : current)
    }).catch(reason => {
      if (!controller.signal.aborted) setLookup({ error: errorText(reason) })
    })
    return () => controller.abort()
  }, [unknown, lookup, data, page, id])
  const title = page === 'paths' ? path?.topic || '学习路径'
    : page === 'learn' ? studyTabs[tab]
    : page === 'reviews' ? '待复习' : page === 'flags' ? '报错记录'
    : page === 'courses' ? '我的课程' : page === 'account' ? (user ? '我的账号' : '登录与注册')
    : page === 'admin' ? '系统管理'
    : page === 'libraries' ? '资料库' : feature?.label || '学习空间'
  useEffect(() => { document.title = title + ' · MasteryPath' }, [title])

  const newPath = (libraryId?: string) => setPathForm({ libraryId })
  const close = () => setPopup(undefined)
  const toggle = () => window.matchMedia('(max-width: 800px)').matches
    ? setOpenMobile(!openMobile) : setCollapsed(!collapsed)

  return (
    <WorkspaceContext.Provider value={{
      ...data, reviews, refreshStudy,
      updatePath: item => {
        reviews.reload()
        setData(data => data && ({ ...data, paths: upsert(data.paths, item) }))
      },
      updateLibrary: item => setData(data => data && ({ ...data, libraries: upsert(data.libraries, item) })),
      removeLibrary: id => setData(data => data && ({ ...data, libraries: data.libraries.filter(l => l.id !== id) })),
      newPath, newLibrary: onCreated => setLibraryForm({ onCreated }),
      notify: (message, tone = 'success') => setNotice({ message, tone, hash: location.hash }),
    }}>
      <div className={['app', collapsed ? 'collapsed' : '', openMobile ? 'open-mobile' : ''].join(' ')}>
        <a className="skip" inert={openMobile} href="#main" onClick={e => {
          e.preventDefault()
          document.querySelector('main')?.focus()
        }}>跳到主要内容</a>
        {openMobile && <button tabIndex={-1} className="shade" aria-label="关闭导航" onClick={toggle} />}
        <aside className="sidebar" ref={sidebar} onClick={e => {
          if ((e.target as HTMLElement).closest('a')) setOpenMobile(false)
        }}>
          <a className="brand" href="#/"><img src="/mark.svg" alt="" />MasteryPath</a>
          <button type="button" className="quick" onClick={() => setPopup('search')}>
            <Search /> 快速查找 <kbd>{/Mac/.test(navigator.platform) ? '⌘ K' : 'Ctrl K'}</kbd>
          </button>
          <nav aria-label="主导航">
            <a href="#/" aria-current={!page ? 'page' : undefined}><House />学习空间</a>
            <a href="#/reviews" aria-current={page === 'reviews' ? 'page' : undefined}>
              <CalendarClock />待复习
              {!!reviews.value?.items.length && <span className="due-badge">{reviews.value.items.length}</span>}
            </a>
            <a href="#/libraries" aria-current={page === 'libraries' ? 'page' : undefined}>
              <LibraryBig />资料库
            </a>
            <a href="#/courses" aria-current={page === 'courses' ? 'page' : undefined}><GraduationCap />我的课程</a>
            {features.filter(item => user || !item.requiresAccount).map(item => <a key={item.page} href={'#/' + item.page} aria-current={page === item.page ? 'page' : undefined}>
              <item.Icon />{item.label}
            </a>)}
            <a href="#/flags" aria-current={page === 'flags' ? 'page' : undefined}><Flag />报错记录</a>
            {user?.isAdmin && <a href="#/admin" aria-current={page === 'admin' ? 'page' : undefined}><ShieldCheck />系统管理</a>}
          </nav>
          <div className="rail-title">
            我的路径
            <IconButton label="新建学习路径" onClick={() => newPath()}><Plus /></IconButton>
          </div>
          <nav className="rail-paths" aria-label="学习路径">
            {data.paths.map(item => (
              <a key={item.id} href={pathHref(item.id)} title={item.topic}
                aria-current={(page === 'paths' || page === 'learn') && item.id === id ? 'page' : undefined}>
                <MapIcon /><span className="truncate">{item.topic}</span>
              </a>
            ))}
            {!data.paths.length && <button className="link subtle" onClick={() => newPath()}><Plus />新建路径</button>}
          </nav>
          <div className="profile">
            <a href="#/account" className="identity-link" aria-label={user ? '我的账号' : '登录或注册'} aria-current={page === 'account' ? 'page' : undefined}>
              <span className="avatar"><UserRound /></span>
              <span className="truncate">{user?.displayName || '访客空间'}
                <small>{user ? (user.isAdmin ? '系统管理员' : me.qualification === 'APPROVED' ? '教师已认证' : '个人账号') : '登录或注册'}</small>
              </span>
            </a>
            <IconButton label="使用帮助" onClick={() => setPopup('help')}><CircleHelp /></IconButton>
          </div>
        </aside>
        <main id="main" tabIndex={-1} inert={openMobile}>
          <header className="topbar">
            <div ref={menuButton}><IconButton label="切换导航" onClick={toggle}><PanelLeft /></IconButton></div>
            <span className="topbar-divider" />
            {page === 'paths' && <><a href="#/">学习空间</a><ChevronRight /></>}
            {page === 'learn' && path && <><a href={pathHref(path.id)} className="study-crumb truncate">{path.topic}</a><ChevronRight /></>}
            {page === 'courses' && id && <><a href="#/courses">我的课程</a><ChevronRight /></>}
            <span className="truncate">{page === 'courses' && id ? (
              id === 'join' ? '加入课程' : screen.section === 'learn' ? studyTabs[tab] : '教学班'
            ) : title}</span>
            <div className="account-quick">
              {user ? <>
                <a className="mailbox" href="#/account/notifications" aria-label={'通知' + (unread ? '，' + unread + ' 条未读' : '')}>
                  <Bell />{!!unread && <i className="notify-dot" />}
                </a>
                <a className="user-label" href="#/account">我的账号</a>
              </> : page !== 'account' && <a href="#/account/login">登录 / 注册</a>}
            </div>
            <IconButton label="搜索路径和资料库" className="mobile-search" onClick={() => setPopup('search')}><Search /></IconButton>
          </header>
          {unknown && !lookup ? <Loading>正在同步学习空间…</Loading>
            : unknown && lookup?.error ? <div className="content"><Problem message={lookup.error} retry={() => setLookup(undefined)} /></div>
            : !page ? <Home /> : page === 'libraries' && !unknown ? <LibraryPage id={id} />
            : page === 'account' ? <AccountPage tab={id} />
            : !user && (page === 'courses' || page === 'admin' || feature?.requiresAccount) ? <SignIn key={screen.hash} returnTo={screen.hash} />
            : page === 'courses' ? <Suspense fallback={<Loading />}>
              <CoursePage screen={screen} key={screen.hash} />
            </Suspense>
            : page === 'admin' ? user?.isAdmin ? <Suspense fallback={<Loading />}>
              <AdminPage tab={id === 'accounts' || id === 'settings' || id === 'audit' ? id : 'applications'} accountId={user.id} key={screen.hash} />
            </Suspense> : <section className="content"><Problem message="需要系统管理员权限。" /><a href="#/" className="link">返回学习空间</a></section>
            : feature ? <Suspense key={screen.hash} fallback={<Loading />}>
              <feature.View route={screen} />
            </Suspense>
            : page === 'reviews' ? <ReviewPage signedIn={!!user} />
            : page === 'flags' ? <FlagPage />
            : page === 'learn' && path ? <StudyPage path={path} pointId={pointId} tab={tab} key={id + '/' + pointId + '/' + tab} />
            : page === 'paths' && path ? <PathPage key={id} path={path} />
              : <div className="content"><h1>找不到这个页面</h1><a className="link" href="#/">返回学习空间</a></div>}
        </main>
        {notice && <div className={'toast ' + notice.tone} role={notice.tone === 'error' ? 'alert' : 'status'}>
          <NoticeIcon />{notice.message}
          <IconButton label="关闭提示" onClick={() => setNotice(undefined)}><X /></IconButton>
        </div>}
        {popup === 'search' && <QuickFind onClose={close} />}
        {popup === 'help' && <Help onClose={close} />}
        {pathForm && <NewPath libraryId={pathForm.libraryId} onClose={() => setPathForm(undefined)} />}
        {libraryForm && <NewLibraryDialog onCreated={libraryForm.onCreated} onClose={() => setLibraryForm(undefined)} />}
      </div>
    </WorkspaceContext.Provider>
  )
}

function QuickFind({ onClose }: { onClose: () => void }) {
  const { paths, libraries } = useWorkspace()
  const [query, setQuery] = useState('')
  const options = [
    ...paths.map(p => ({ label: p.topic, href: pathHref(p.id), icon: <MapIcon />, kind: '学习路径' })),
    ...libraries.map(l => ({ label: l.name, href: libraryHref(l.id), icon: <LibraryBig />, kind: '资料库' })),
  ].filter(o => o.label.toLowerCase().includes(query.trim().toLowerCase()))
  return (
    <Modal title="快速查找" onClose={onClose}>
      <div className="modal-body">
        <input className="input" data-initial aria-label="查找名称" placeholder="搜索路径或资料库"
          value={query} onChange={e => setQuery(e.target.value)}
          onKeyDown={e => {
            if (e.key === 'Enter' && !e.nativeEvent.isComposing && options[0]) {
              location.hash = options[0].href
              onClose()
            }
          }} />
        <div className="quick-results">
          {options.map(o => <a key={o.href} href={o.href} onClick={onClose}>
            {o.icon}<span className="truncate">{o.label}</span><small>{o.kind}</small><ArrowUpRight />
          </a>)}
          {!options.length && <p className="muted">{query ? '没有找到匹配的名称。' : '目前还没有路径或资料库。'}</p>}
        </div>
      </div>
    </Modal>
  )
}

function Help({ onClose }: { onClose: () => void }) {
  return (
    <Modal title="如何开始学习" onClose={onClose}>
      <div className="modal-body explain">
        <h3>从一个主题开始</h3>
        <p>创建学习路径，添加模块和知识点。用上下箭头调整顺序，保存后再选点查找资料。</p>
        <h3>让讲义围绕知识点组织</h3>
        <p>新建资料库，上传 PDF、TXT 或 Markdown，然后在路径里关联这个库。只有生效的版本会进入检索。</p>
        <h3>提问、练习与复习</h3>
        <p>从地图选择知识点，向导师提问，跟随教练或做题卡。没有模型时可以自建简答卡。有效判分会更新进度，到期待复习清单自动列出该点。</p>
        <h3>保护你的个人空间</h3>
        <p>数据保存在服务端。当前浏览器的会话是进入该空间的凭据，清除网站数据后可能无法找回。请勿在公用设备保存私人资料。</p>
      </div>
    </Modal>
  )
}
