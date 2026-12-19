<script setup lang="ts">
/**
 * 快捷入口（0.43.0 起与侧栏「我的常用」共用同一份收藏夹）。
 *
 * 原来这里是**硬编码的 5 个入口**（合同 / 任务 / 客户 / 审批 / 结算）—— 与一线员工
 * （模型中心工单、检验）完全无关。现在分两块：
 * 1. **我的常用**：`useShortcuts()` 的收藏夹（prefs `navShortcuts`，与 `ShortcutBar`、
 *    侧栏 hover 星标同一份数据），用户自己配；
 * 2. **快捷操作**：保留原硬编码的「新建 / 常用」入口作为补充，按权限过滤，
 *    且**去掉与收藏夹重复的 path**（收藏优先）。
 */
import { computed } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { Document, List, User, Stamp, Money, StarFilled } from '@element-plus/icons-vue'
import WidgetShell from './WidgetShell.vue'
import { useAuthStore } from '@/stores/auth'
import { useShortcuts } from '@/composables/useShortcuts'

defineOptions({ name: 'QuickLinks' })

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()
const { shortcuts } = useShortcuts()

const allLinks = [
  { key: 'contract', labelKey: 'workbench.shortcutContract', path: '/contract/contracts/new', perm: 'contract:create', icon: Document },
  { key: 'task', labelKey: 'workbench.shortcutTask', path: '/task/tasks/new', perm: 'task:create', icon: List },
  { key: 'customer', labelKey: 'workbench.shortcutCustomer', path: '/crm/customers', perm: 'crm:customer:create', icon: User },
  { key: 'approval', labelKey: 'workbench.shortcutApproval', path: '/approval', perm: 'approval:view', icon: Stamp },
  { key: 'settlement', labelKey: 'workbench.shortcutSettlement', path: '/finance/settlements', perm: 'finance:settlement:list', icon: Money },
] as const

/** 收藏夹里已有的 path 不再重复出现在「快捷操作」里 */
const links = computed(() => {
  const fav = new Set(shortcuts.value.map((s) => s.path))
  return allLinks.filter((l) => auth.hasPerm(l.perm) && !fav.has(l.path))
})
</script>

<template>
  <WidgetShell :title="t('workbench.widget.quickLinks')">
    <div v-if="shortcuts.length" class="block">
      <div class="block-title">{{ t('common.nav.favorites') }}</div>
      <div class="link-grid">
        <button
          v-for="s in shortcuts"
          :key="`fav-${s.path}`"
          class="link-btn"
          @click="router.push(s.path)"
        >
          <el-icon class="link-icon"><StarFilled /></el-icon>
          <span class="link-label">{{ s.title }}</span>
        </button>
      </div>
    </div>

    <div v-if="links.length" class="block">
      <div class="block-title">{{ t('workbench.shortcut') }}</div>
      <div class="link-grid">
        <button v-for="l in links" :key="l.key" class="link-btn" @click="router.push(l.path)">
          <el-icon class="link-icon"><component :is="l.icon" /></el-icon>
          <span class="link-label">{{ t(l.labelKey) }}</span>
        </button>
      </div>
    </div>

    <div v-if="!shortcuts.length && !links.length" class="empty">{{ t('workbench.emptyLinks') }}</div>
  </WidgetShell>
</template>

<style scoped>
.block + .block {
  margin-top: var(--bs-space-3);
  padding-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.block-title {
  margin-bottom: var(--bs-space-2);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  font-weight: 600;
}

.link-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(120px, 1fr));
  gap: var(--bs-space-2);
}

.link-btn {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-3) var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-app);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
  cursor: pointer;
  transition:
    border-color var(--bs-duration) var(--bs-ease),
    box-shadow var(--bs-duration) var(--bs-ease);
}

.link-btn:hover {
  border-color: var(--bs-color-primary);
  box-shadow: var(--bs-shadow-elevation1);
}

.link-icon {
  font-size: var(--bs-typography-font-size-xl);
  color: var(--bs-color-primary);
}

.link-label {
  max-width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.empty {
  padding: var(--bs-space-4) 0;
  text-align: center;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
