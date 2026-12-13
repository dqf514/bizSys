<script setup lang="ts">
/**
 * 统一状态机操作条（模型中心 0.34.0）。
 *
 * 数据源是后端 `GET …/{id}/transitions`：前端**不自己判断**「当前状态能点什么」，
 * 按钮由后端下发的边渲染，权限 / 守卫拦截由后端说了算：
 *
 * - `allowed=true` → 直接派发 `select(action)`；
 * - `reason='need_fields'` → 按钮可点，弹出 `NeedFields` 补齐必填字段后再派发；
 * - 其余（`forbidden` / 守卫拦截）→ 置灰，tooltip 说明原因。
 *
 * 真正的权限校验仍在后端 `apply_transition`（入口宽、边严），这里只是少让人点空按钮。
 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import NeedFields from './NeedFields.vue'
import type { LedgerFieldKind, TransitionItem } from '@/api/types'

defineOptions({ name: 'TransitionBar' })

const props = withDefaults(
  defineProps<{
    items: TransitionItem[]
    loading?: boolean
    /** 透传给 NeedFields 的字段控件规格（台账页把 `/meta` 的字段规格传进来；缺省 = 全部 textarea） */
    needSpecs?: Record<string, { kind?: LedgerFieldKind; options?: Record<string, string> }>
    /** 透传给 NeedFields 的字段标签（i18n 文案优先于后端 `needLabels`） */
    needLabels?: Record<string, string>
  }>(),
  { loading: false, needSpecs: () => ({}), needLabels: () => ({}) },
)

const emit = defineEmits<{
  (e: 'select', action: string, values: Record<string, unknown>): void
}>()

const { t, te } = useI18n()

const pending = ref<TransitionItem | null>(null)
const needVisible = ref(false)

function labelOf(item: TransitionItem): string {
  return item.labelKey && te(item.labelKey) ? t(item.labelKey) : item.label || item.action
}

/** 置灰：只有「缺必填」要放行去补齐，其余一律不可点 */
function isDisabled(item: TransitionItem): boolean {
  return !item.allowed && item.reason !== 'need_fields'
}

function tipOf(item: TransitionItem): string {
  if (item.allowed) return labelOf(item)
  if (item.reason === 'forbidden') return t('common.flow.forbidden')
  if (item.reason === 'need_fields') return t('common.flow.needFields')
  return item.reason || t('common.flow.blocked')
}

function buttonType(item: TransitionItem): 'primary' | 'danger' | 'default' {
  if (item.action === 'reject' || item.action === 'void') return 'danger'
  if (item.action === 'submit' || item.action === 'approve') return 'primary'
  return 'default'
}

function onClick(item: TransitionItem) {
  if (isDisabled(item)) return
  const missing = item.needFields?.length
  if (missing) {
    pending.value = item
    needVisible.value = true
    return
  }
  emit('select', item.action, {})
}

function onNeedSubmit(values: Record<string, unknown>) {
  if (!pending.value) return
  emit('select', pending.value.action, values)
  pending.value = null
}
</script>

<template>
  <div class="transition-bar">
    <el-tooltip
      v-for="item in props.items"
      :key="item.action"
      :content="tipOf(item)"
      placement="top"
      :show-after="200"
    >
      <el-button
        size="small"
        :type="buttonType(item)"
        :disabled="isDisabled(item)"
        :loading="props.loading"
        @click="onClick(item)"
      >
        {{ labelOf(item) }}
      </el-button>
    </el-tooltip>

    <NeedFields
      v-model="needVisible"
      :item="pending"
      :specs="props.needSpecs"
      :labels="props.needLabels"
      @submit="onNeedSubmit"
    />
  </div>
</template>

<style scoped>
.transition-bar {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  align-items: center;
}
</style>
