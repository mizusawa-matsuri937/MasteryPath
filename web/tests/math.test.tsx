import { render } from '@testing-library/react'
import { expect, test } from 'vitest'
import { MathText } from '../src/study/MathText'

test('render delimited math and keep incomplete or invalid expressions readable', () => {
  const { container, rerender } = render(<MathText text={'已知 $x^2$，求 \\(x+1\\) 和 $$1+2$$、\\[x^2\\]。'} />)
  expect(container.querySelectorAll('.katex')).toHaveLength(4)
  expect(container.querySelectorAll('.katex-display')).toHaveLength(2)
  rerender(<MathText text={'未完成 $x^2'} />)
  expect(container).toHaveTextContent('未完成 $x^2')
  rerender(<MathText text={'未知 $\\badcommand$'} />)
  expect(container).toHaveTextContent('未知 $\\badcommand$')
})

test('does not create HTML from text or accept remote resource and URL commands', () => {
  const { container } = render(<MathText text={'<span>文本</span> $\\href{https://example.invalid}{a}$ $\\includegraphics{https://example.invalid/x}$'} />)
  expect(container).toHaveTextContent('<span>文本</span>')
  expect(container.querySelectorAll('img, a, script')).toHaveLength(0)
})
