import { rmSync } from 'node:fs'
import { dirname, resolve } from 'node:path'
import { fileURLToPath } from 'node:url'
import { build } from 'esbuild'

const root = resolve(dirname(fileURLToPath(import.meta.url)), '..')
const outDir = resolve(root, 'dist-test')
rmSync(outDir, { recursive: true, force: true })

for (const entry of ['config', 'loopback', 'updateFlow']) {
  await build({
    entryPoints: [resolve(root, `src/${entry}.ts`)],
    bundle: true,
    platform: 'node',
    target: 'node20',
    format: 'cjs',
    external: ['electron'],
    outfile: resolve(outDir, `${entry}.cjs`),
    logLevel: 'warning',
  })
}
