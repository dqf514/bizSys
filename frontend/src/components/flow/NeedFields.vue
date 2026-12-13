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
 */
import { reactive, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import type { TransitionItem } from '@/api/types'

defineOptions({ name: 'NeedFields' })

const props = defineProps<{
  modelValue: boolean
  item: TransitionItem | null
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'submit', values: Record<string, unknown>): void
}>()

const { t } = useI18n()

const values = reactive<Record<string, string>>({})

watch(
  () => props.item,
  (item) => {
    for (const key of Object.keys(values)) delete values[key]
    for (const field of item?.needFields ?? []) values[field] = ''
  },
  { immediate: true },
)

function labelOf(field: string): string {
  return props.item?.needLabels?.[field] || field
}

function onSubmit() {
  const fields = props.item?.needFields ?? []
  const missing = fields.filter((f) => !(values[f] ?? '').trim())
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
        <el-input v-model="values[field]" type="textarea" :rows="3" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:modelValue', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="onSubmit">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
