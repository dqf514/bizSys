<script setup lang="ts">
import { computed, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useRoute } from 'vue-router'
import { useTabsStore } from '@/stores/tabs'
import ShortcutBar from './ShortcutBar.vue'

const route = useRoute()
const tabsStore = useTabsStore()

const includeNames = computed(() =>
  tabsStore.tabs.filter((tab) => tab.keepAlive && tab.componentName).map((tab) => tab.componentName as string),
)

// scroll restore for list pages (keyed by tab.key, matching tabs store)
const scrollRef = ref<HTMLElement>()

function currentTabKey() {
  return (route.meta?.tabKey as string) || route.path
}

function rememberScroll() {
  const el = scrollRef.value
  if (!el) return
  tabsStore.updateScroll(currentTabKey(), el.scrollTop)
}

/**
 * 滚动位置恢复。
 *
 * 不能只在 nextTick 里设一次 scrollTop：切回列表页时页面还没挂载完，
 * `useListPage` 的 onActivated 会重新 load()，表格此刻是空的 → scrollHeight 很小，
 * 浏览器把 scrollTop 钳到 0，「滚动记忆」等于没做。
 *
 * 这里改成**有界轮询**：直到内容高度足够滚到目标位置（或用户自己开始滚）为止。
 * 布局组件不动，47+ 个页面零改动。
 */
const RESTORE_INTERVAL_MS = 120
const RESTORE_MAX_TRIES = 25 // ≈3s，够覆盖慢接口；超时即放弃，避免永久占用定时器
let restoreTimer: ReturnType<typeof setTimeout> | null = null
let restoreTries = 0
let restoring = false

function stopRestore() {
  if (restoreTimer) {
    clearTimeout(restoreTimer)
    restoreTimer = null
  }
  restoring = false
}

function tryRestore() {
  restoreTimer = null
  const el = scrollRef.value
  if (!el) return
  const target = tabsStore.getScroll(currentTabKey())
  if (target <= 0) {
    stopRestore()
    return
  }
  // 内容高度够滚到目标位置才写 scrollTop —— 恢复期间**不**写任何中间值，
  // 否则自己触发的 scroll 事件会被误判成「用户开始滚」而中断恢复。
  if (el.scrollHeight - el.clientHeight >= target) {
    stopRestore()
    el.scrollTop = target
    return
  }
  if (restoreTries >= RESTORE_MAX_TRIES) {
    stopRestore()
    return
  }
  restoreTries += 1
  restoreTimer = setTimeout(tryRestore, RESTORE_INTERVAL_MS)
}

function restoreScroll() {
  stopRestore()
  restoreTries = 0
  restoring = true
  void nextTick(() => {
    tryRestore()
  })
}

/** 恢复过程中用户主动滚动 → 立刻让位，不要跟用户抢滚动条 */
function onScroll() {
  if (restoring) stopRestore()
  rememberScroll()
}

onMounted(() => {
  restoreScroll()
})

onBeforeUnmount(() => {
  stopRestore()
})

watch(
  () => route.path,
  () => {
    restoreScroll()
  },
)
</script>

<template>
  <div class="tab-workspace">
    <ShortcutBar />

    <div ref="scrollRef" class="tab-content" @scroll.passive="onScroll">
      <router-view v-slot="{ Component }">
        <!-- 不用 Transition 包 KeepAlive：路由重建后 out-in 状态机会卡死导致空白；
             入场动效改为组件根节点的 CSS 动画（见 motion.css .page-anim） -->
        <KeepAlive :include="includeNames">
          <component :is="Component" :key="route.path" class="page-anim" />
        </KeepAlive>
      </router-view>
    </div>
  </div>
</template>

<style scoped>
.tab-workspace {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

.tab-content {
  flex: 1;
  min-height: 0;
  overflow: auto;
  background: var(--bs-color-bg-app);
}

@media (max-width: 767px) {
  .tab-content {
    padding-bottom: calc(var(--bs-layout-mobile-dock-height) + env(safe-area-inset-bottom) + var(--bs-space-10) + var(--bs-space-6));
  }
}
</style>
