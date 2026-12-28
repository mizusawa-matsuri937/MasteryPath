import { expect, test } from 'vitest'
import { answerParts } from '../src/study/answerParts'

test('只将独立的正整数标记交给引用核验。中文和连续引用不受影响', () => {
  const body = '中文[1][2]，正文 [3] [99]。foo[0] / a[1][2] query_1[4] fn()[1] b[i][1] [0] [01]'
  expect(answerParts(body).filter(part => part.kind === 'reference').map(part => part.value))
    .toEqual(['[1]', '[2]', '[3]', '[99]'])
})

test('公式、示例代码、数组和链接中的中括号保留原文', () => {
  for (const value of [
    '令 $f[n]=x[0]+x[1]$', '$$f[n]=x[1] + x[2]$$', '\\(m [1]\\)', '\\[m [1] \\]',
    'a[0][1]', 'foo[1][2]', '`[1]`', '``a = [1]``', '```js\nconst a = [1]\n```',
    '~~~\nb = [2]\n~~~', '[1](https://example.invalid)', 'https://example.invalid/[1]', '[图表][1]', '[1][图表]', '[1]: https://example.invalid',
  ]) {
    const parts = answerParts(value)
    expect(parts.map(part => part.value).join('')).toBe(value)
    expect(parts.every(part => part.kind !== 'reference'), value).toBe(true)
  }
})

test('中文标点结束网址，下一句的引用仍可识别', () => {
  for (const mark of '。，；！？、：）】》”’') {
    const parts = answerParts('https://example.invalid/[1]' + mark + '依据[1]')
    expect(parts[0]).toEqual({ kind: 'literal', value: 'https://example.invalid/[1]' })
    expect(parts.filter(part => part.kind === 'reference')).toEqual([{ kind: 'reference', value: '[1]', number: 1 }])
  }
})
