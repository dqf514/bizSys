import { rmSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const outDir = resolve(root, 'dist')
rmSync(outDir, { recursive: true, force: true })

const common = {
  bundle: true,
  platform: 'node',
  target: 'node20',
  format: 'cjs',
  sourcemap: false,
  logLevel: 'info',
}

await build({
  ...common,
  entryPoints: [resolve(root, 'src/main.ts')],
  external: ['electron', 'electron-updater'],
  outfile: resolve(outDir, 'main.cjs'),
})

await build({
  ...common,
  entryPoints: [resolve(root, 'src/preload.ts')],
  external: ['electron'],
  outfile: resolve(outDir, 'preload.cjs'),
})
