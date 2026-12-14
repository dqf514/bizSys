import { describe, expect, it } from 'vitest'
import guideMd from './guide.md?raw'
import {
  inlineTokens,
  parseMarkdown,
  plainText,
  sectionText,
  slugify,
  toSections,
  toToc,
} from './markdown'

describe('markdown parsing', () => {
  const src = [
    '# 标题', // scan-literal-ignore
    '',
    '第一段第一行', // scan-literal-ignore
    '第一段第二行', // scan-literal-ignore
    '',
    '## 二级', // scan-literal-ignore
    '',
    '- 列表一', // scan-literal-ignore
    '- 列表二', // scan-literal-ignore
    '',
    '1. 有序一', // scan-literal-ignore
    '2. 有序二', // scan-literal-ignore
    '',
    '### 三级', // scan-literal-ignore
    '',
    '| 列 A | 列 B |', // scan-literal-ignore
    '| --- | --- |',
    '| 值 1 | 值 2 |', // scan-literal-ignore
    '',
    '> 引用内容', // scan-literal-ignore
    '',
    '```',
    'const a = 1',
    '```',
    '',
    '含 **加粗** 与 `代码` 与 [链接](https://example.com) 的段落', // scan-literal-ignore
  ].join('\n')

  const blocks = parseMarkdown(src)

  it('splits blocks by type in order', () => {
    expect(blocks.map((b) => b.type)).toEqual([
      'h1',
      'p',
      'h2',
      'ul',
      'ol',
      'h3',
      'table',
      'quote',
      'code',
      'p',
    ])
  })

  it('merges consecutive non-empty lines into a paragraph', () => {
    expect(blocks[1]?.text).toBe('第一段第一行 第一段第二行') // scan-literal-ignore
  })

  it('strips list markers', () => {
    expect(blocks[3]?.items).toEqual(['列表一', '列表二']) // scan-literal-ignore
    expect(blocks[4]?.items).toEqual(['有序一', '有序二']) // scan-literal-ignore
  })

  it('table keeps header row and skips the separator', () => {
    expect(blocks[6]?.rows).toEqual([
      ['列 A', '列 B'], // scan-literal-ignore
      ['值 1', '值 2'], // scan-literal-ignore
    ])
  })

  it('code block keeps raw text', () => {
    expect(blocks[8]?.code).toBe('const a = 1')
  })

  it('headings get anchors', () => {
    expect(blocks[0]?.id).toBe(slugify('标题')) // scan-literal-ignore
    expect(blocks[2]?.id).toBe(slugify('二级')) // scan-literal-ignore
  })
})

describe('inline tokens', () => {
  it('splits into tokens (no v-html)', () => {
    expect(inlineTokens('甲 **乙** 与 `丙` 与 [丁](https://x.test)')).toEqual([ // scan-literal-ignore
      { type: 'text', text: '甲 ' }, // scan-literal-ignore
      { type: 'strong', text: '乙' }, // scan-literal-ignore
      { type: 'text', text: ' 与 ' }, // scan-literal-ignore
      { type: 'code', text: '丙' }, // scan-literal-ignore
      { type: 'text', text: ' 与 ' }, // scan-literal-ignore
      { type: 'link', text: '丁', href: 'https://x.test' }, // scan-literal-ignore
    ])
  })

  it('plain text when there is no marker', () => {
    expect(inlineTokens('普通文本')).toEqual([{ type: 'text', text: '普通文本' }]) // scan-literal-ignore
  })

  it('plainText strips markers', () => {
    expect(plainText('**甲** 与 `乙`')).toBe('甲 与 乙') // scan-literal-ignore
  })
})

describe('sections and toc', () => {
  const blocks = parseMarkdown(['# 总标题', '', '前言', '', '## 第一章', '', '正文', '', '### 小节', '', '## 第二章', '', '内容'].join('\n')) // scan-literal-ignore

  it('splits by h2, content before the first h2 goes to an empty section', () => {
    const sections = toSections(blocks)
    expect(sections.map((s) => s.title)).toEqual(['', '第一章', '第二章']) // scan-literal-ignore
    expect(sections[1]?.blocks.some((b) => b.type === 'h3')).toBe(true)
  })

  it('toc only collects h2 / h3', () => {
    expect(toToc(blocks).map((t) => `${t.level}:${t.title}`)).toEqual(['2:第一章', '3:小节', '2:第二章']) // scan-literal-ignore
  })

  it('search text covers table and list content', () => {
    const sections = toSections(parseMarkdown(['## 章', '', '| A | B |', '| --- | --- |', '| 1 | 2 |'].join('\n'))) // scan-literal-ignore
    expect(sectionText(sections[0] as never)).toContain('1 2')
  })
})

describe('guide content', () => {
  const blocks = parseMarkdown(guideMd)
  const toc = toToc(blocks)

  it('has a toc with unique anchors', () => {
    expect(toc.length).toBeGreaterThan(15)
    const ids = toc.map((t) => t.id)
    expect(new Set(ids).size).toBe(ids.length)
  })

  it('section titles are unique', () => {
    const titles = toc.filter((t) => t.level === 2).map((t) => t.title)
    expect(new Set(titles).size).toBe(titles.length)
  })

  it('content is substantial and has no empty blocks', () => {
    expect(blocks.length).toBeGreaterThan(80)
    expect(blocks.filter((b) => b.type === 'table').length).toBeGreaterThan(5)
    expect(blocks.filter((b) => b.type === 'ul' || b.type === 'ol').length).toBeGreaterThan(10)
    expect(blocks.every((b) => (b.text ?? b.code ?? (b.items ?? []).join('') ?? '').trim().length > 0 || b.type === 'table')).toBe(
      true,
    )
  })
})
