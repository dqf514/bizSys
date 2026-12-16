<script setup lang="ts">
/**
 * 数据表「字段设置」popover（FB202612160013 / 视图个性化）：
 * 列显示/隐藏 + 列宽自定义，按用户持久化（useColumnSettings）。
 * 由 ResponsiveTable 在分页条右侧渲染 —— 全站数据表（ListTable / LedgerPage）自动获得。
 */
import { computed } from 'vue'
import { useI18n } from 'vue-i18n'
import { Setting } from '@element-plus/icons-vue'
import type { ListColumn } from '@/components/list/types'
import type { ColumnSettingsState } from '@/composables/useColumnSettings'

defineOptions({ name: 'ColumnSettings' })

const props = defineProps<{
  /** 全量列（含被隐藏的）——设置面板始终列出所有可配置列 */
  columns: ListColumn[]
  state: ColumnSettingsState
  isCustomized: boolean
}>()

const emit = defineEmits<{
  (e: 'toggle', prop: string): void
  (e: 'setWidth', prop: string, width: number | null | undefined): void
  (e: 'reset'): void
}>()

const { t } = useI18n()

const hiddenSet = computed(() => new Set(props.state.hidden))

function labelOf(col: ListColumn) {
  // labelKey 的译文在组件外解析更省事：这里直接用 t（popover 内容按需渲染）
  return col.labelKey ? t(col.labelKey) : (col.label ?? col.prop)
}

/** 最后一列可见时禁止再隐藏（表格不允许全空） */
function canHide(col: ListColumn): boolean {
  if (!hiddenSet.value.has(col.prop)) return true
  const visibleCount = props.columns.filter((c) => !hiddenSet.value.has(c.prop)).length
  return visibleCount > 1
}

function widthOf(col: ListColumn): number | null {
  return props.state.widths[col.prop] ?? null
}
</script>

<template>
  <el-popover placement="top-end" :width="320" trigger="click" popper-class="column-settings-popper">
    <template #reference>
      <el-button
        size="small"
        text
        class="col-settings-btn"
        :class="{ 'is-customized': props.isCustomized }"
        :title="t('common.table.columnSetting')"
        :aria-label="t('common.table.columnSetting')"
      >
        <el-icon><Setting /></el-icon>
      </el-button>
    </template>
    <div class="col-settings">
      <div class="col-settings-head">
        <span class="col-settings-title">{{ t('common.table.columnSetting') }}</span>
        <el-button link type="primary" size="small" :disabled="!props.isCustomized" @click="emit('reset')">
          {{ t('common.table.columnSettingsReset') }}
        </el-button>
      </div>
      <el-scrollbar max-height="320px">
        <div v-for="col in props.columns" :key="col.prop" class="col-settings-row">
          <el-checkbox
            :model-value="!hiddenSet.has(col.prop)"
            :disabled="!canHide(col)"
            @change="emit('toggle', col.prop)"
          >
            <span class="col-settings-label">{{ labelOf(col) }}</span>
          </el-checkbox>
          <el-input-number
            :model-value="widthOf(col)"
            size="small"
            :min="60"
            :max="1200"
            :step="10"
            :placeholder="t('common.table.columnSettingsWidthPlaceholder')"
            controls-position="right"
            class="col-settings-width"
            @update:model-value="(v: number | null | undefined) => emit('setWidth', col.prop, v)"
          />
        </div>
      </el-scrollbar>
      <div class="col-settings-hint">{{ t('common.table.columnSettingsHint') }}</div>
    </div>
  </el-popover>
</template>

<style scoped>
.col-settings-btn.is-customized {
  color: var(--bs-color-brand-primary);
}

.col-settings-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--bs-space-2);
}

.col-settings-title {
  font-weight: 600;
  font-size: var(--bs-typography-font-size-sm);
}

.col-settings-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  padding: 2px 0;
}

.col-settings-label {
  font-size: var(--bs-typography-font-size-sm);
}

.col-settings-width {
  width: 120px;
  flex: none;
}

.col-settings-hint {
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
