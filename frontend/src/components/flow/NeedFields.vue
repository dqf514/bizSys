<script setup lang="ts">
/**
 * 状态流转的必填字段补齐表单（模型中心 0.34.0）。
 *
 * 统一状态机的边可以声明 `need`（如驳回必须给意见）。后端 `GET …/{id}/transitions`
 * 会把「这条边还缺哪些字段」下发（`missingFields` + `needLabels`），本组件按需弹出，
 * 收齐后由父组件调用 `POST …/{id}/transition`。
 *
 * 字段名保持后端给的**列名**（如 `reject_reason`）—— 后端 `apply_transition` 列名与
 * camelCase 别名都收，这里不另做转换，避免两套键名。
 *
 * **可选的控件规格（0.36.0）**：默认所有字段都是 textarea（报价 / 结项页的口径不变）。
 * 台账页会把 `GET …/meta` 的字段规格经 `specs` 传进来，让 select / number / date 型必填
 * 渲染成下拉 / 数字 / 日期，而不是逼用户在文本框里手打枚举码。
 */
import { reactive, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import type { LedgerFieldKind, TransitionItem } from '@/api/types'

defineOptions({ name: 'NeedFields' })

/** 单个必填字段的控件规格（列名 → 规格） */
export interface NeedFieldSpec {
  kind?: LedgerFieldKind
  /** `{英文码: 界面文案}` —— 标签已由调用方翻译好 */
  options?: Record<string, string>
}

const props = withDefaults(
  defineProps<{
    modelValue: boolean
    item: TransitionItem | null
    /** 可选：字段控件规格（缺省 = 全部 textarea，保持既有行为） */
    specs?: Record<string, NeedFieldSpec>
    /** 可选：字段标签覆盖（i18n 文案优先于后端 `needLabels`） */
    labels?: Record<string, string>
  }>(),
  {
    specs: () => ({}),
    labels: () => ({}),
  },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'submit', values: Record<string, unknown>): void
}>()

const { t } = useI18n()

const values = reactive<Record<string, unknown>>({})

watch(
  () => props.item,
  (item) => {
    for (const key of Object.keys(values)) delete values[key]
    for (const field of item?.needFields ?? []) values[field] = ''
  },
  { immediate: true },
)

function labelOf(field: string): string {
  return props.labels?.[field] || props.item?.needLabels?.[field] || field
}

function kindOf(field: string): LedgerFieldKind {
  return props.specs?.[field]?.kind ?? 'textarea'
}

function optionsOf(field: string): Record<string, string> {
  return props.specs?.[field]?.options ?? {}
}

function numberOf(field: string): number | undefined {
  const v = values[field]
  return typeof v === 'number' ? v : undefined
}

function textOf(field: string): string {
  const v = values[field]
  return typeof v === 'string' ? v : v === undefined || v === null ? '' : String(v)
}

function setValue(field: string, value: unknown): void {
  values[field] = value === undefined ? null : value
}

function isBlank(value: unknown): boolean {
  if (value === undefined || value === null) return true
  // 数字 0 / 布尔 false 都是有效值，不能当成「没填」
  return typeof value === 'string' && !value.trim()
}

function onSubmit() {
  const fields = props.item?.needFields ?? []
  const missing = fields.filter((f) => isBlank(values[f]))
  if (missing.length) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  emit('submit', { ...values })
  emit('update:modelValue', false)
}
</script>

<template>
  <el-dialog
    :model-value="props.modelValue"
    :title="t('common.flow.needFieldsTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-form label-width="110px">
      <el-form-item v-for="field in props.item?.needFields ?? []" :key="field" :label="labelOf(field)">
        <el-select
          v-if="kindOf(field) === 'select'"
          :model-value="textOf(field)"
          clearable
          style="width: 100%"
          @update:model-value="(v: string) => setValue(field, v)"
        >
          <el-option
            v-for="(label, code) in optionsOf(field)"
            :key="code"
            :label="label"
            :value="code"
          />
        </el-select>
        <el-input-number
          v-else-if="kindOf(field) === 'number' || kindOf(field) === 'int'"
          :model-value="numberOf(field)"
          :precision="kindOf(field) === 'int' ? 0 : undefined"
          controls-position="right"
          style="width: 100%"
          @update:model-value="(v: number | undefined) => setValue(field, v)"
        />
        <el-date-picker
          v-else-if="kindOf(field) === 'date'"
          :model-value="textOf(field)"
          type="date"
          value-format="YYYY-MM-DD"
          style="width: 100%"
          @update:model-value="(v: string) => setValue(field, v)"
        />
        <el-input
          v-else-if="kindOf(field) === 'textarea'"
          :model-value="textOf(field)"
          type="textarea"
          :rows="3"
          @update:model-value="(v: string) => setValue(field, v)"
        />
        <el-input
          v-else
          :model-value="textOf(field)"
          @update:model-value="(v: string) => setValue(field, v)"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="onSubmit">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
