#!/usr/bin/env node
/**
 * Scan .vue/.ts for hardcoded Chinese literals (excluding locales/ and comments).
 * Warn-only by default; pass --strict to exit 1.
 */
import { readdirSync, readFileSync, statSync } from 'node:fs'
import { join, dirname, extname, relative } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const srcDir = join(here, '..', 'src')
const strict = process.argv.includes('--strict')

const SKIP_DIRS = new Set(['locales', 'node_modules', 'dist', 'styles'])
const EXTS = new Set(['.ts', '.vue'])
/**
 * 硬编码中文检测范围。
 *
 * 旧实现只有 CJK 统一表意文字 `[一-鿿]`，**不含 CJK 标点（U+3000–303F）与全角
 * （U+FF00–FFEF）** —— `，：、。（）？！；～【` 全部 matched=false，36 行显示字面量
 * （门户 / 工时填报 / 文档中心等）逃过 CI 闸门，英文模式下这些位置渲染中文标点。
 */
const CJK = /[\u4e00-\u9fff\u3000-\u303f\uff00-\uffef]/

function walk(dir, out = []) {
  for (const name of readdirSync(dir)) {
    const p = join(dir, name)
    const st = statSync(p)
    if (st.isDirectory()) {
      if (!SKIP_DIRS.has(name)) walk(p, out)
    } else if (EXTS.has(extname(name))) {
      out.push(p)
    }
  }
  return out
}

/**
 * 去掉注释，但**必须保留换行**。
 *
 * 旧实现把多行注释整段删掉，连带换行一起没了 → 115 个文件的报错行号偏移
 * （最严重 api/admin.ts 偏 22 行），真出现违规时开发者会改错行。
 * 这里把注释体逐字符替换成空格（换行原样保留），行号与列号都不漂移。
 */
function stripComments(code) {
  const blank = (m) => m.replace(/[^\n]/g, ' ')
  return code
    .replace(/\/\*[\s\S]*?\*\//g, blank)
    // `[ \t]*` 而不是 `\s*`：后者会连换行一起吃掉，同样造成行号漂移
    .replace(/^[ \t]*\/\/.*$/gm, '')
    // 行尾注释：要求 `//` 前是空白，避免误伤 `'https://…'` 这类字符串里的双斜杠
    .replace(/([ \t])\/\/[^\n]*/g, '$1')
    .replace(/<!--[\s\S]*?-->/g, blank)
}

/** 行内豁免标记：用于「确实需要中文字面量、但不是界面文案」的地方（如正则里的全角分隔符） */
const IGNORE_MARK = 'scan-literal-ignore'

const findings = []
for (const file of walk(srcDir)) {
  const raw = readFileSync(file, 'utf8')
  const code = stripComments(raw)
  const rawLines = raw.split('\n')
  const lines = code.split('\n')
  lines.forEach((line, i) => {
    if (!CJK.test(line)) return
    // 显式豁免（原始行上带标记；注释已被剥掉，所以要看 rawLines）
    if ((rawLines[i] ?? '').includes(IGNORE_MARK)) return
    // allow i18n key-ish comments already stripped; allow import paths
    if (/from\s+['"]/.test(line) && !CJK.test(line.replace(/from\s+['"][^'"]+['"]/g, ''))) return
    findings.push({ file: relative(srcDir, file), line: i + 1, text: line.trim().slice(0, 120) })
  })
}

if (findings.length === 0) {
  console.log('[scan-literal] OK — no hardcoded Chinese literals')
  process.exit(0)
}

console.log(`[scan-literal] found ${findings.length} line(s) with Chinese literals:`)
for (const f of findings) {
  console.log(`  src/${f.file}:${f.line}  ${f.text}`)
}
if (strict) process.exit(1)
process.exit(0)
