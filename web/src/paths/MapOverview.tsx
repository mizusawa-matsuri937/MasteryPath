import { useLayoutEffect, useRef, useState, type KeyboardEvent, type PointerEvent } from 'react'
import { BookOpen, GitFork, Lightbulb, LocateFixed, Minus, Plus, Shapes } from 'lucide-react'
import { activePoints, type Path, type Point } from '../model'
import './MapOverview.css'

const pointIcons = { '概念': Lightbulb, '记忆': BookOpen, '流程': GitFork, '设计': Shapes }
const levels = [75, 85, 100, 115, 130, 150]

export function MapOverview({ path, selectedId, onSelect }: {
  path: Path
  selectedId?: string
  onSelect: (point: Point) => void
}) {
  const [level, setLevel] = useState(2)
  const viewport = useRef<HTMLDivElement>(null)
  const current = useRef<HTMLButtonElement>(null)
  const drag = useRef<{ x: number; y: number } | null>(null)
  const points = activePoints(path)
  const selected = points.find(p => p.id === selectedId)
  const tabStop = selected ?? points[0]

  // Keep the point in view when the adjacent panel changes selection, without moving the page.
  function reveal(center: boolean) {
    const frame = viewport.current
    const node = current.current
    if (!frame || !node) return
    const bounds = frame.getBoundingClientRect()
    const rect = node.getBoundingClientRect()
    if (center || rect.top < bounds.top + 6 || rect.bottom > bounds.bottom - 6) {
      frame.scrollTop += rect.top - bounds.top + (rect.height - frame.clientHeight) / 2
    }
    if (center || rect.left < bounds.left + 6 || rect.right > bounds.right - 6) {
      frame.scrollLeft += rect.left - bounds.left + (rect.width - frame.clientWidth) / 2
    }
  }
  useLayoutEffect(() => reveal(false), [selectedId, level, path.revision])

  function navigate(event: KeyboardEvent<HTMLButtonElement>, point: Point) {
    if (event.altKey || event.ctrlKey || event.metaKey) return
    const index = points.indexOf(point)
    const target = ({
      ArrowDown: index + 1, ArrowUp: index - 1, ArrowRight: index + 1, ArrowLeft: index - 1,
      Home: 0, End: points.length - 1,
    } as Record<string, number>)[event.key]
    if (target === undefined) return
    event.preventDefault()
    if (!points[target] || target === index) return
    viewport.current?.querySelectorAll<HTMLButtonElement>('button:enabled')[target]?.focus({ preventScroll: true })
    onSelect(points[target])
  }

  function startDrag(event: PointerEvent<HTMLDivElement>) {
    if (event.pointerType !== 'mouse' || event.button !== 0 || (event.target as Element).closest('button')) return
    const frame = event.currentTarget
    if (frame.scrollWidth <= frame.clientWidth && frame.scrollHeight <= frame.clientHeight) return
    drag.current = { x: event.clientX + frame.scrollLeft, y: event.clientY + frame.scrollTop }
    frame.setPointerCapture(event.pointerId)
    frame.classList.add('mp-panning')
  }

  return (
    <div className="mp-overview">
      <div className="mp-zoom">
        <button type="button" disabled={level === 0} aria-label="缩小地图" onClick={() => setLevel(level - 1)}><Minus /></button>
        <button type="button" aria-label="重置缩放" title="重置缩放" onClick={() => setLevel(2)}>{levels[level]}%</button>
        <button type="button" disabled={level === levels.length - 1} aria-label="放大地图" onClick={() => setLevel(level + 1)}><Plus /></button>
        <button type="button" className="mp-locate" disabled={!selected} onClick={() => {
          reveal(true)
          current.current?.focus({ preventScroll: true })
        }}><LocateFixed />定位当前点</button>
      </div>
      <div ref={viewport} role="region" aria-label="知识地图全图" className="mp-map-window"
        onPointerDown={startDrag}
        onPointerMove={e => {
          if (!drag.current) return
          e.currentTarget.scrollLeft = drag.current.x - e.clientX
          e.currentTarget.scrollTop = drag.current.y - e.clientY
        }}
        onLostPointerCapture={e => {
          drag.current = null
          e.currentTarget.classList.remove('mp-panning')
        }}>
        <div className="mp-tree" style={{ fontSize: levels[level] + '%' }}>
          <strong className="mp-topic" title={path.topic}><span>{path.topic}</span></strong>
          <ol className="mp-branches">
            {path.modules.map((module, index) => (
              <li className="mp-branch" key={module.id} data-current={!!selected && module.points.includes(selected)}>
                <h3 className="mp-branch-name" title={module.title}>
                  <span>{String(index + 1).padStart(2, '0')}</span><span>{module.title}</span>
                </h3>
                <ul className="mp-leaves" aria-label={module.title}>
                  {!module.points.length && <li className="mp-leaf"><span className="mp-unfilled">暂无知识点</span></li>}
                  {module.points.map(point => {
                    const Icon = pointIcons[point.type]
                    const chosen = point === selected
                    return (
                      <li className="mp-leaf" key={point.id} data-current={chosen}>
                        <button type="button" ref={chosen ? current : undefined}
                          title={point.name} disabled={!point.active} aria-pressed={chosen} tabIndex={point === tabStop ? 0 : -1}
                          onClick={() => onSelect(point)} onKeyDown={e => navigate(e, point)}>
                          <Icon aria-hidden data-kind={point.type} />
                          <span>{point.name}</span>
                          <small>{point.active ? point.type : '已停用'}</small>
                        </button>
                      </li>
                    )
                  })}
                </ul>
              </li>
            ))}
            {!path.modules.length && <li className="mp-branch"><span className="mp-unfilled">暂无模块</span></li>}
          </ol>
        </div>
      </div>
    </div>
  )
}
