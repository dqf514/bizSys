/**
 * 指南用的极简 Markdown 解析（0.50.0）。
 *
 * **刻意不引第三方库**：指南只需要标题 / 段落 / 列表 / 表格 / 代码块 / 引用 / 行内强调，
 * 引入 markdown-it 之类的依赖只为渲染一份内部文档不划算（也会拖慢首屏 chunk）。
 *
 * **不用 `v-html`**：行内标记解析成 token 数组，由 `MdInline.vue` 用组件渲染 ——
 * 既过 ESLint 的 `vue/no-v-html`，也不会把内容当 HTML 执行。
 *
 * 支持的语法：
 * - `#` / `##` / `###` 标题（自动生成锚点 id，供目录跳转）
 * - 空行分段；`-` / `*` 无序列表；`1.` 有序列表
 * - `| a | b |` 表格（第二行 `---` 视为表头分隔）
 * - ``` 代码块；`>` 引用
 * - 行内：`**加粗**`、`` `代码` ``、`[文字](链接)`
 *
 * 不支持（指南里别用）：图片、HTML 标签、嵌套列表、脚注、任务列表。
 */

export type MdBlockType = 'h1' | 'h2' | 'h3' | 'p' | 'ul' | 'ol' | 'table' | 'code' | 'quote'

export interface MdBlock {
  type: MdBlockType
  /** 标题锚点（只有 h1/h2/h3 有） */
  id?: string
  /** 段落 / 标题 / 引用的**原文**（行内标记未展开） */
  text?: string
  /** 列表项原文 */
  items?: string[]
  /** 表格：rows[0] 是表头（单元格原文） */
  rows?: string[][]
  /** 代码块原文 */
  code?: string
}

export interface MdSection {
  /** h2 的锚点；正文第一个 h2 之前的内容归到 `''` */
  id: string
  title: string
  blocks: MdBlock[]
}

export interface MdToken {
  type: 'text' | 'code' | 'strong' | 'link'
  text: string
  href?: string
}

/** 标题 → 锚点（保留中文与字母数字，其余折叠成 -） */
export function slugify(text: string): string {
  const base = text
    .trim()
    .toLowerCase()
    .replace(/[^\p{L}\p{N}]+/gu, '-')
    .replace(/^-+|-+$/g, '')
  return base || 'section'
}

/** 去掉行内标记，给目录 / 检索用 */
export function plainText(raw: string): string {
  return raw
    .replace(/`([^`]+)`/g, '$1')
    .replace(/\*\*([^*]+)\*\*/g, '$1')
    .replace(/\[([^\]]+)\]\(([^)\s]+)\)/g, '$1')
    .trim()
}

const INLINE_RE = /(`[^`]+`|\*\*[^*]+\*\*|\[[^\]]+\]\([^)\s]+\))/

/** 行内标记 → token 数组（按出现顺序，未匹配的部分是纯文本） */
export function inlineTokens(raw: string): MdToken[] {
  const out: MdToken[] = []
  let rest = raw
  while (rest) {
    const m = INLINE_RE.exec(rest)
    if (!m || m.index === undefined) {
      out.push({ type: 'text', text: rest })
      break
    }
    if (m.index > 0) out.push({ type: 'text', text: rest.slice(0, m.index) })
    const token = m[0]
    if (token.startsWith('`')) {
      out.push({ type: 'code', text: token.slice(1, -1) })
    } else if (token.startsWith('**')) {
      out.push({ type: 'strong', text: token.slice(2, -2) })
    } else {
      const link = /^\[([^\]]+)\]\(([^)\s]+)\)$/.exec(token)
      out.push({ type: 'link', text: link?.[1] ?? token, href: link?.[2] ?? '' })
    }
    rest = rest.slice(m.index + token.length)
  }
  return out
}

function splitRow(line: string): string[] {
  return line
    .replace(/^\|/, '')
    .replace(/\|$/, '')
    .split('|')
    .map((c) => c.trim())
}

const LIST_RE = /^([-*]|\d+\.)\s+/

export function parseMarkdown(src: string): MdBlock[] {
  const lines = src.replace(/\r\n/g, '\n').split('\n')
  /** `noUncheckedIndexedAccess` 下 `lines[i]` 是 `string | undefined`，统一走这里 */
  const at = (n: number): string => lines[n] ?? ''
  const blocks: MdBlock[] = []
  let i = 0

  while (i < lines.length) {
    const trimmed = at(i).trim()

    if (!trimmed) {
      i += 1
      continue
    }

    // 代码块
    if (trimmed.startsWith('```')) {
      const body: string[] = []
      i += 1
      while (i < lines.length && !at(i).trim().startsWith('```')) {
        body.push(at(i))
        i += 1
      }
      i += 1
      blocks.push({ type: 'code', code: body.join('\n') })
      continue
    }

    // 标题
    const heading = /^(#{1,3})\s+(.*)$/.exec(trimmed)
    if (heading) {
      const level = heading[1]?.length === 1 ? 'h1' : heading[1]?.length === 2 ? 'h2' : 'h3'
      const text = (heading[2] ?? '').trim()
      blocks.push({ type: level, id: slugify(text), text })
      i += 1
      continue
    }

    // 表格（当前行有 | 且下一行也是表格行）
    if (trimmed.includes('|') && at(i + 1).trim().startsWith('|')) {
      const rows: string[][] = [splitRow(trimmed)]
      i += 2 // 跳过表头与分隔行
      while (i < lines.length && at(i).trim().includes('|')) {
        rows.push(splitRow(at(i).trim()))
        i += 1
      }
      blocks.push({ type: 'table', rows })
      continue
    }

    // 引用
    if (trimmed.startsWith('>')) {
      const body: string[] = []
      while (i < lines.length && at(i).trim().startsWith('>')) {
        body.push(at(i).trim().replace(/^>\s?/, ''))
        i += 1
      }
      blocks.push({ type: 'quote', text: body.join(' ') })
      continue
    }

    // 列表
    if (LIST_RE.test(trimmed)) {
      const ordered = /^\d+\.\s+/.test(trimmed)
      const items: string[] = []
      while (i < lines.length && LIST_RE.test(at(i).trim())) {
        items.push(at(i).trim().replace(LIST_RE, ''))
        i += 1
      }
      blocks.push({ type: ordered ? 'ol' : 'ul', items })
      continue
    }

    // 段落（连续非空行合并）
    const para: string[] = []
    while (
      i < lines.length &&
      at(i).trim() &&
      !/^(#{1,3}\s|```|>)/.test(at(i).trim()) &&
      !LIST_RE.test(at(i).trim())
    ) {
      para.push(at(i).trim())
      i += 1
    }
    if (para.length) blocks.push({ type: 'p', text: para.join(' ') })
    else i += 1
  }

  return blocks
}

/** 按 h2 切分章节（h3 留在所属 h2 段内），供检索与目录使用 */
export function toSections(blocks: MdBlock[]): MdSection[] {
  const sections: MdSection[] = [{ id: '', title: '', blocks: [] }]
  for (const block of blocks) {
    if (block.type === 'h2') {
      sections.push({ id: block.id ?? '', title: plainText(block.text ?? ''), blocks: [block] })
      continue
    }
    sections[sections.length - 1]?.blocks.push(block)
  }
  return sections.filter((s) => s.blocks.length > 0)
}

/** 目录项：h2 + h3 */
export function toToc(blocks: MdBlock[]): Array<{ id: string; title: string; level: 2 | 3 }> {
  return blocks
    .filter((b) => b.type === 'h2' || b.type === 'h3')
    .map((b) => ({ id: b.id ?? '', title: plainText(b.text ?? ''), level: b.type === 'h2' ? 2 : 3 }))
}

/** 章节纯文本（检索用） */
export function sectionText(section: MdSection): string {
  return section.blocks
    .map((b) => {
      if (b.type === 'table') return (b.rows ?? []).map((r) => r.join(' ')).join(' ')
      if (b.type === 'ul' || b.type === 'ol') return (b.items ?? []).join(' ')
      if (b.type === 'code') return b.code ?? ''
      return b.text ?? ''
    })
    .join(' ')
    .toLowerCase()
}
