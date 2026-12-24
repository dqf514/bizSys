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
    emptyOutDir: true,
    /**
     * 包体预算：单 chunk 上限 1000KB。
     *
     * 实测（0.94.0）：入口 `index-*.js` ~110KB；语言包拆成 `locale-zh-CN` / `locale-en-US`
     * 懒加载 chunk（只下载当前语言）；登录页 Three.js 风洞场景在首屏稳定 800ms 后再异步加载
     *（`three.module` ~753KB，reduced-motion / saveData 下不加载）。
     * `vendor-element` 保持独立分包（~930KB / gzip ~300KB）：因 `src/plugins/element-plus.ts`
     * 全局注册组件，若去掉该分包会被 Rollup 合并进首屏入口（实测入口膨胀至 ~733KB），
     * 独立分包可让组件库跨版本部署命中浏览器缓存，业务代码发布无需重下组件库。
     */
    chunkSizeWarningLimit: 1000,
    rollupOptions: {
      output: {
        /**
         * 手工分包（函数式，因为要同时按「路径」分组 locale 与按「包名」分组 vendor）：
         * - `locale-zh-CN` / `locale-en-US`：语言包按 locale 懒加载（见 src/i18n.ts），
         *   两种语言各自一个 chunk，用户只下载当前语言。
         * - `vendor-element`：Element Plus 独立分包（独立缓存，不混入首屏入口）。
         * - `vendor-icons` / `vendor-vue`：图标与框架基座。
         * - `vendor-pinyin`：拼音词典，由 `useNavSearch` 后台动态 import 懒加载，不进首屏外壳包。
         */
        manualChunks(id) {
          if (id.includes('/src/locales/zh-CN/')) return 'locale-zh-CN'
          if (id.includes('/src/locales/en-US/')) return 'locale-en-US'
          if (!id.includes('node_modules')) return undefined
          if (id.includes('@element-plus/icons-vue')) return 'vendor-icons'
          if (id.includes('element-plus')) return 'vendor-element'
          if (id.includes('pinyin-pro')) return 'vendor-pinyin'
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
