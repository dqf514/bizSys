<script setup lang="ts">
/**
 * 悬空软引用诊断（模型中心 0.39.0）—— **只读，不清洗**。
 *
 * 跨域引用一律不建 DB 外键（加外键会把「一键清空」与回收站的删除顺序绑死），存在性只在
 * 写入时校验；存量数据可能留下指向已删 / 从未存在的主数据的行。这里只负责把它们
 * **摆出来给管理员看**：把 `hr_authorization.scope_device_id` 置空等于把「限某设备」
 * 放宽成「不限设备」，那是放宽权限，所以本页**没有任何写操作**。
 *
 * `checks` 恒为全部检查项（服务端口径），`code` 只过滤样本行 —— 白名单外的 code 按「全部」处理。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import type { McOrphanCheck, McOrphanItem, McOrphans } from '@/api/types'

const props = withDefaults(
  defineProps<{
    data: McOrphans | null
    loading?: boolean
    /** 当前只看哪一条检查（空 = 全部） */
    code?: string
  }>(),
  {
    loading: false,
    code: '',
  },
)

const emit = defineEmits<{
  (e: 'select', code: string): void
}>()

const { t } = useI18n()

const checkColumns: ListColumn[] = [
  { prop: 'label', labelKey: 'modelcenter.qc.orphans.check', minWidth: 200 },
  { prop: 'table', labelKey: 'modelcenter.qc.orphans.table', width: 170 },
  { prop: 'column', labelKey: 'modelcenter.qc.orphans.column', width: 140 },
  { prop: 'refTable', labelKey: 'modelcenter.qc.orphans.refTable', width: 170 },
  { prop: 'refColumn', labelKey: 'modelcenter.qc.orphans.refColumn', width: 130 },
  { prop: 'count', labelKey: 'modelcenter.qc.orphans.count', width: 90, align: 'right', slot: 'count' },
  { prop: 'error', labelKey: 'modelcenter.qc.orphans.error', minWidth: 160, slot: 'error' },
]

const itemColumns: ListColumn[] = [
  { prop: 'label', labelKey: 'modelcenter.qc.orphans.check', minWidth: 180 },
  { prop: 'rowLabel', labelKey: 'modelcenter.qc.orphans.rowLabel', width: 170, showOverflowTooltip: true },
  { prop: 'rowId', labelKey: 'modelcenter.qc.orphans.rowId', width: 90, align: 'right' },
  { prop: 'refValue', labelKey: 'modelcenter.qc.orphans.refValue', width: 170, showOverflowTooltip: true },
  { prop: 'table', labelKey: 'modelcenter.qc.orphans.table', width: 170 },
  { prop: 'column', labelKey: 'modelcenter.qc.orphans.column', width: 140 },
  { prop: 'refTable', labelKey: 'modelcenter.qc.orphans.refTable', minWidth: 150 },
]

const checks = computed<McOrphanCheck[]>(() => props.data?.checks ?? [])
const items = computed<McOrphanItem[]>(() => props.data?.items ?? [])

const checkOptions = computed(() => [
  { label: t('common.action.all'), value: '' },
  ...checks.value.map((c) => ({ label: `${c.label} (${c.count})`, value: c.code })),
])
</script>

<template>
  <div class="orphan-table">
    <el-alert type="info" :closable="false" :title="t('modelcenter.qc.orphans.readOnlyTip')" />

    <div class="orphan-toolbar">
      <span class="orphan-toolbar-label">{{ t('modelcenter.qc.orphans.filterCheck') }}</span>
      <el-select
        :model-value="props.code"
        style="width: 280px"
        @update:model-value="emit('select', String($event ?? ''))"
      >
        <el-option v-for="opt in checkOptions" :key="opt.value || 'all'" :label="opt.label" :value="opt.value" />
      </el-select>
      <span class="orphan-total">
        {{ t('modelcenter.qc.orphans.total') }}: {{ props.data?.total ?? 0 }}
      </span>
    </div>

    <div class="orphan-section">
      <ListTable
        :columns="checkColumns"
        :data="checks"
        :loading="props.loading"
        :show-pagination="false"
        height="320"
      >
        <template #count="{ row }">
          <span :class="{ 'is-zero': !row.count }">{{ row.count }}</span>
        </template>
        <template #error="{ row }">
          <el-tag v-if="row.skipped" size="small" type="warning" effect="light" round>
            {{ t('modelcenter.qc.orphans.skipped') }}
          </el-tag>
          <span v-else class="orphan-error">{{ row.error || '-' }}</span>
        </template>
      </ListTable>
    </div>

    <div class="orphan-section">
      <ListTable
        :columns="itemColumns"
        :data="items"
        :loading="props.loading"
        :show-pagination="false"
        height="360"
      />
    </div>
  </div>
</template>

<style scoped>
.orphan-table {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.orphan-toolbar {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: var(--bs-space-2);
}

.orphan-toolbar-label {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}

.orphan-total {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.orphan-section {
  min-width: 0;
}

.orphan-error {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.is-zero {
  color: var(--bs-color-fg-muted);
}
</style>
