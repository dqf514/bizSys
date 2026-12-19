<script setup lang="ts">
/**
 * Fiori 对象页头（0.64.0）：业务对象详情页的统一头部。
 *
 * 结构（参照 SAP Fiori Object Page 头部）：
 * - 行 1：返回按钮 + 标题 + 状态标签（左）/ 操作区（右）；
 * - 行 2（可选）：`meta` 插槽放关键事实 chips（编号 / 客户 / 日期 / 金额…），
 *   让「这是什么对象、处于什么状态、关键数值」一屏可读，不必下钻到页签。
 *
 * 与 `.bs-page-header`（列表页轻页头）区分：对象页头承载状态与关键事实，视觉更重。
 * 不改页面滚动模型（非 sticky）—— 详情页仍是 `.bs-page--scroll` 自滚。
 */
import BackButton from '@/components/common/BackButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'

defineOptions({ name: 'ObjectPageHeader' })

defineProps<{
  title?: string
  /** 语义状态码（渲染 StatusTag） */
  status?: string
  /** StatusTag 的 i18n 前缀（如 contract.contract.status） */
  statusPrefix?: string
  /** 返回目标路由；不传则不渲染返回按钮 */
  backTo?: string
}>()
</script>

<template>
  <div class="obj-header">
    <div class="obj-head-row">
      <div class="obj-head-left">
        <BackButton v-if="backTo" :to="backTo" />
        <h1 class="obj-title">{{ title }}</h1>
        <!-- status 插槽：状态色/文案有自定义口径的页面（如 feedback / review / closure）
             自行渲染；不传则回落 StatusTag（status + i18n 前缀） -->
        <slot name="status">
          <StatusTag v-if="status" :status="status" :i18n-prefix="statusPrefix" />
        </slot>
      </div>
      <div v-if="$slots.actions" class="obj-head-actions">
        <slot name="actions" />
      </div>
    </div>
    <div v-if="$slots.meta" class="obj-meta">
      <slot name="meta" />
    </div>
  </div>
</template>

<style scoped>
.obj-header {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

.obj-head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.obj-head-left {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  min-width: 0;
}

.obj-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.obj-head-actions {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

/* 关键事实 chips：标签灰 + 值默认色，横向可换行 */
.obj-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-1) var(--bs-space-4);
}

.obj-meta :deep(.obj-meta-item) {
  display: inline-flex;
  align-items: baseline;
  gap: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-sm);
}

.obj-meta :deep(.obj-meta-label) {
  color: var(--bs-color-fg-muted);
}

.obj-meta :deep(.obj-meta-value) {
  color: var(--bs-color-fg-default);
  font-weight: 600;
  font-variant-numeric: tabular-nums;
}
</style>
