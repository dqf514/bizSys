<script setup lang="ts">
import { computed, inject } from 'vue'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import { LIST_PAGE_STATE } from '@/composables/useListPage'

const props = defineProps<{
  title?: string
  loading?: boolean
  /**
   * 显式错误态（优先于 inject）。
   * 一个页面里调了多次 `useListPage` 时，inject 只能拿到最后一次 provide 的那个，
   * 这类页面必须显式传 `:error` / `@retry`，否则错误条会指向错误的列表。
   */
  error?: string | null
}>()

const emit = defineEmits<{
  (e: 'retry'): void
}>()

const { t } = useI18n()
/**
 * 错误态默认由 `useListPage` 通过 provide 注入，页面无需逐个接 `:error` / `@retry`。
 * 没有用 useListPage 的页面 inject 不到 → 不渲染错误条（行为不变）。
 */
const listState = inject(LIST_PAGE_STATE, null)
const error = computed(() => (props.error !== undefined ? props.error : (listState?.error.value ?? null)))

function retry() {
  if (props.error !== undefined) emit('retry')
  else listState?.retry()
}
</script>

<template>
  <div class="bs-page bs-page--fill list-page" v-loading="loading">
    <PageHeader :title="title">
      <template #actions>
        <slot name="actions" />
      </template>
    </PageHeader>

    <div v-if="$slots.searchBar" class="list-page-search">
      <slot name="searchBar" />
    </div>

    <div v-if="$slots.statusTabs" class="list-page-tabs">
      <slot name="statusTabs" />
    </div>

    <div v-if="$slots.toolbar" class="list-page-toolbar">
      <slot name="toolbar" />
    </div>

    <!-- 加载失败：toast 消失后用户仍能分清「没数据」和「加载失败」，并有重试入口 -->
    <div v-if="error" class="list-page-error" role="alert">
      <slot name="error" :error="error" :retry="retry">
        <el-alert
          type="error"
          :title="t('common.message.loadFailed')"
          :description="error"
          show-icon
          :closable="false"
          class="list-page-error-alert"
        />
        <el-button type="primary" plain @click="retry">
          {{ t('common.action.retry') }}
        </el-button>
      </slot>
    </div>

    <div v-if="$slots.table" class="list-page-table">
      <slot name="table" />
    </div>

    <slot />
  </div>
</template>

<style scoped>
.list-page {
  /* 承重链：el-table 拿的是 height="100%"，父链一旦没有确定高度表格就会塌成 0 高 */
  height: 100%;
  min-height: 0;
  /* 外层页面已提供内容边距时，父级设 --list-page-padding: 0，避免双重内边距 */
  padding: var(--list-page-padding, var(--bs-layout-content-padding));
}

/* 检索区：白卡 */
.list-page-search {
  flex-shrink: 0;
  padding: var(--bs-space-2) var(--bs-layout-content-padding);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

/* 页签区：与检索区同规格的白卡，使页签文字与检索字段左边线对齐 */
.list-page-tabs {
  flex-shrink: 0;
  padding: 0;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

/* 卡片自带边框，去掉页签条自身的下边框，避免双线 */
.list-page-tabs :deep(.status-tabs) {
  border-bottom: none;
}

/* 首个页签补左内边距，使页签文字与检索字段左边线对齐 */
.list-page-tabs :deep(.status-tab:first-child) {
  padding-left: var(--bs-layout-content-padding);
}

.list-page-toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-shrink: 0;
}

.list-page-error {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  flex-shrink: 0;
}

.list-page-error-alert {
  flex: 1;
  min-width: 0;
}

.list-page-table {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  display: flex;
  flex-direction: column;
}
</style>
