import { createApp } from 'vue'
import { createPinia } from 'pinia'
import 'element-plus/theme-chalk/dark/css-vars.css'
import App from './App.vue'
import i18n, { setupI18n } from './i18n'
import router from './router'
import { setupGuards } from './router/guards'
import { permission } from './directives/permission'
import { setupElementPlus } from './plugins/element-plus'
import { setupIcons } from './icons'
import './styles/tokens.css'
import './styles/element-vars.css'
import './styles/reset.css'
import './styles/page.css'
import './styles/ep-fiori.css'
import './styles/motion.css'
import './styles/mobile.css'

const app = createApp(App)
app.use(createPinia())
app.use(i18n)
app.use(router)
setupGuards(router)
setupElementPlus(app)
setupIcons(app)

app.directive('permission', permission)

// a11y：Element Plus 图标组件根节点是 <svg> 且默认无 aria-hidden；
// 全局限顶为装饰性图标统一补上，避免读屏器读出无意义 "image"
app.mixin({
  mounted() {
    const el = this.$el
    if (el instanceof SVGElement && !el.hasAttribute('aria-hidden')) {
      el.setAttribute('aria-hidden', 'true')
    }
  },
})

// 全局错误边界（FB202612150008 / FB202612160002「整站白屏/黑屏」的放大器就是这里缺兜底）：
// Vue 3 没有内置错误边界，渲染期未捕获异常会卸载整棵组件树。现在全局接住：
// console 留完整堆栈（排查现场）+ 页面顶部弹一条可见提示，把「单点异常 → 全站白屏」
// 降级为「单点异常 → 可见报错」；不静默、不自动刷新（避免丢用户正在填的表单）。
// 样式只引用设计令牌（亮/暗主题自动跟随），不硬编码颜色。
app.config.errorHandler = (err, _instance, info) => {
  console.error(`[bizSys] uncaught error (${info}):`, err)
  try {
    const key = 'bs.globalErrorHint'
    if (sessionStorage.getItem(key)) return // 同一会话只提示一次，避免异常风暴刷屏
    sessionStorage.setItem(key, '1')
    const box = document.createElement('div')
    box.setAttribute('role', 'alert')
    box.style.cssText = [
      'position:fixed',
      'top:16px',
      'left:50%',
      'transform:translateX(-50%)',
      'z-index:99999',
      'max-width:80%',
      'padding:10px 16px',
      'border-radius:8px',
      'background:var(--bs-color-semantic-danger-soft)',
      'color:var(--bs-color-semantic-danger)',
      'border:1px solid var(--bs-color-semantic-danger)',
      'font-size:13px',
      'line-height:1.5',
      'box-shadow:0 4px 12px rgba(0,0,0,0.12)',
    ].join(';')
    box.textContent = i18n.global.t('common.message.globalErrorHint')
    document.body.appendChild(box)
    window.setTimeout(() => box.remove(), 15000)
  } catch {
    /* 提示自身失败不级联 */
  }
}

// 非路由场景的动态 import 失败兜底（与 router.onError 同策：整页刷新一次）
window.addEventListener('unhandledrejection', (e) => {
  const msg = String(e.reason?.message ?? e.reason ?? '')
  if (
    msg.includes('Failed to fetch dynamically imported module') ||
    msg.includes('error loading dynamically imported module') ||
    msg.includes('Loading chunk')
  ) {
    const key = `bs.chunkReload:${window.location.pathname}`
    if (!sessionStorage.getItem(key)) {
      sessionStorage.setItem(key, '1')
      window.location.reload()
    }
  }
})

// 语言包按 locale 懒加载：等当前语言就绪再挂载，否则首屏会渲染出一屏裸 key
setupI18n()
  .catch((e: unknown) => {
    console.error('[i18n] failed to load locale messages; the UI will render raw i18n keys', e)
  })
  .finally(() => {
    app.mount('#app')
  })
