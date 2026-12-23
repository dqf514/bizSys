import { fileURLToPath, URL } from 'node:url'
import { defineConfig } from 'vitest/config'
import vue from '@vitejs/plugin-vue'

export default defineConfig({
  plugins: [vue()],
  test: {
    environment: 'jsdom',
    include: ['src/**/*.test.ts'],
  },
  resolve: {
    alias: {
      '@': fileURLToPath(new URL('./src', import.meta.url)),
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': {
        target: 'http://127.0.0.1:8000',
        changeOrigin: true,
      },
    },
  },
  build: {
    /**
     * 包体预算：单 chunk 上限 1000KB。
     *
     * 现状（实测）：入口 `index-*.js` 已从 960KB 降到 ~72KB；语言包拆成
     * `locale-zh-CN` / `locale-en-US` 两个懒加载 chunk（各 ~160KB，只下载当前语言）。
     * 唯一仍超旧 700KB 阈值的是 `vendor-element`（~930KB / gzip 300KB）——
     * 根因是 `src/plugins/element-plus.ts` 从 `element-plus` 根导入 57 个组件，
     * Rollup 无法跨 chunk 做按需裁剪。真正的修法是 `unplugin-vue-components`
     * 自动按需引入，但那是**新 npm 依赖**（本轮不允许装包），所以这里只做
     * manualChunks 拆分并把阈值提到 1000KB，避免构建噪音掩盖真正的新增膨胀。
     */
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      output: {
        /**
         * 手工分包（函数式，因为要同时按「路径」分组 locale 与按「包名」分组 vendor）：
         * - `locale-zh-CN` / `locale-en-US`：语言包按 locale 懒加载（见 src/i18n.ts），
         *   两种语言各自一个 chunk，用户只下载当前语言。
         * - `vendor-element`：Element Plus 此前全量落进入口 chunk（首屏 index-*.js 960KB），
         *   拆出来后入口只剩业务代码。
         * - `vendor-icons` / `vendor-vue`：图标与框架基座。
         */
        manualChunks(id) {
          if (id.includes('/src/locales/zh-CN/')) return 'locale-zh-CN'
          if (id.includes('/src/locales/en-US/')) return 'locale-en-US'
          if (!id.includes('node_modules')) return undefined
          if (id.includes('@element-plus/icons-vue')) return 'vendor-icons'
          if (id.includes('element-plus')) return 'vendor-element'
          if (/[\\/]node_modules[\\/](\.pnpm[\\/][^\\/]*[\\/]node_modules[\\/])?(vue|@vue|vue-router|pinia|vue-i18n|axios)[\\/]/.test(id)) {
            return 'vendor-vue'
          }
          return undefined
        },
      },
    },
  },
  css: {
    preprocessorOptions: {
      scss: {
        api: 'modern-compiler',
        additionalData: '',
      },
    },
  },
})
