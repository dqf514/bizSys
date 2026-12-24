import { existsSync, readFileSync, readdirSync, writeFileSync } from 'node:fs'
import { createRequire } from 'node:module'
import { dirname, join } from 'node:path'
import { fileURLToPath } from 'node:url'

/**
 * 扫描 src 下全部 .vue 模板里的 <el-xxx> 与 <ElXxx> 标签，自动生成
 * src/plugins/element-plus.ts 的组件导入、全局注册数组与样式导入三处清单。
 *
 * 用法：
 *   node scripts/sync-element-plus.mjs           # 重新生成
 *   node scripts/sync-element-plus.mjs --check   # CI 门禁：不一致退出码 1
 */
const here = dirname(fileURLToPath(import.meta.url))
const root = join(here, '..')
const target = join(root, 'src/plugins/element-plus.ts')
const checkOnly = process.argv.includes('--check')

function walk(dir, out = []) {
  for (const entry of readdirSync(dir, { withFileTypes: true })) {
    const p = join(dir, entry.name)
    if (entry.isDirectory()) walk(p, out)
    else if (entry.isFile() && entry.name.endsWith('.vue')) out.push(p)
  }
  return out
}

function kebabToPascalEl(kebab) {
  return (
    'El' +
    kebab
      .split('-')
      .map((s) => s.charAt(0).toUpperCase() + s.slice(1))
      .join('')
  )
}

const kebabs = new Set()
for (const file of walk(join(root, 'src'))) {
  const text = readFileSync(file, 'utf8')
  for (const m of text.matchAll(/<el-([a-z0-9-]+)/g)) kebabs.add(m[1])
  for (const m of text.matchAll(/<El([A-Z][A-Za-z0-9]*)/g)) {
    kebabs.add(m[1].replace(/([a-z0-9])([A-Z])/g, '$1-$2').toLowerCase())
  }
}

const requireFromRoot = createRequire(join(root, 'package.json'))
const epPkg = requireFromRoot.resolve('element-plus/package.json')
const epRoot = dirname(epPkg)

for (const k of kebabs) {
  const styleEntry = join(epRoot, 'es/components', k, 'style', 'css.mjs')
  if (!existsSync(styleEntry)) {
    console.error(`[element-plus-sync] ${k} is not a valid Element Plus component (missing ${styleEntry})`)
    process.exit(2)
  }
}

const sortedKebabs = [...kebabs].sort()
const compKebabs = sortedKebabs.filter((k) => k !== 'loading')
const importNames = new Set(compKebabs.map(kebabToPascalEl))
importNames.add('ElLoading')
const sortedImports = [...importNames].sort((a, b) => (a < b ? -1 : a > b ? 1 : 0))

const styleKebabs = new Set([...sortedKebabs, 'message', 'message-box', 'loading'])
const sortedStyles = [...styleKebabs].sort()

const lines = []
lines.push('/**')
lines.push(' * Element Plus 按需引入（UI-B 包体瘦身）—— 本文件由 `scripts/sync-element-plus.mjs` 自动生成，请勿手改。')
lines.push(' * 模板新增/删除 el-* 标签后运行 `pnpm element:sync`（CI 通过 `pnpm element:check` 拦截漏同步）。')
lines.push(' * ElLoading 通过 app.use 注册 v-loading 指令；ElMessage / ElMessageBox 走函数调用，仅引入样式。')
lines.push(' */')
lines.push("import type { App, Component } from 'vue'")
lines.push('import {')
for (const name of sortedImports) lines.push(`  ${name},`)
lines.push("} from 'element-plus'")
lines.push('')
for (const k of sortedStyles) lines.push(`import 'element-plus/es/components/${k}/style/css'`)
lines.push('')
lines.push('const components: Component[] = [')
for (const k of compKebabs) lines.push(`  ${kebabToPascalEl(k)},`)
lines.push(']')
lines.push('')
lines.push('export function setupElementPlus(app: App) {')
lines.push('  for (const comp of components) app.component((comp as { name: string }).name, comp)')
lines.push('  app.use(ElLoading) // registers the v-loading directive')
lines.push('}')
lines.push('')

const generated = lines.join('\n')
if (checkOnly) {
  const current = existsSync(target) ? readFileSync(target, 'utf8').replace(/\r\n/g, '\n') : ''
  if (current !== generated) {
    console.error('[element-plus-sync] src/plugins/element-plus.ts 与模板扫描结果不一致，请运行 pnpm element:sync 并提交')
    process.exit(1)
  }
  console.log(`[element-plus-sync] OK — ${compKebabs.length} components, ${sortedStyles.length} style entries in sync`)
} else {
  writeFileSync(target, generated, 'utf8')
  console.log(`[element-plus-sync] wrote ${compKebabs.length} components, ${sortedStyles.length} style entries`)
}
