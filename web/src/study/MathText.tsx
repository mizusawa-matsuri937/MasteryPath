import { useLayoutEffect, useRef } from 'react'
import katex from 'katex'
import 'katex/dist/katex.min.css'
import './math.css'

const formula = /(\$\$[\s\S]+?\$\$|\\\[[\s\S]+?\\\]|\\\([\s\S]+?\\\)|\$[^\n$]+?\$)/g

function Formula({ raw }: { raw: string }) {
  const ref = useRef<HTMLSpanElement>(null)
  useLayoutEffect(() => {
    const node = ref.current!
    const displayMode = raw.startsWith('$$') || raw.startsWith('\\[')
    const edge = raw.startsWith('$') && !displayMode ? 1 : 2
    try {
      katex.render(raw.slice(edge, -edge), node, {
        displayMode, throwOnError: true, trust: false, strict: 'error', maxExpand: 500, maxSize: 15,
      })
    } catch {
      node.textContent = raw
    }
  }, [raw])
  return <span ref={ref} />
}

// Unfinished expressions in a stream remain plain text until the closing delimiter arrives.
export function MathText({ text }: { text: string }) {
  return (
    <span className="math-text">
      {text.split(formula).map((part, i) => i % 2 ? <Formula raw={part} key={i} /> : part)}
    </span>
  )
}
