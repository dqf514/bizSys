<script setup lang="ts">
import { computed, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { MagicStick } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaAttachmentFile, OaField } from '@/api/types'
import { recognizeOaReceipt } from '@/api/oa'
import OaAttachmentField from './OaAttachmentField.vue'

const props = withDefaults(
  defineProps<{ field: OaField; fields: OaField[]; modelValue?: unknown; formData: Record<string, unknown>; disabled?: boolean }>(),
  { disabled: false },
)
const emit = defineEmits<{
  'update:modelValue': [OaAttachmentFile[]]
  'apply-data': [Record<string, unknown>]
}>()
const { t } = useI18n()
const loading = ref(false)
const resultVisible = ref(false)
const result = ref<Record<string, unknown>>({})
const files = computed<OaAttachmentFile[]>(() => (Array.isArray(props.modelValue) ? (props.modelValue as OaAttachmentFile[]) : []))
const labels = computed(() => Object.fromEntries(props.fields.map((field) => [field.key, field.label])))

async function recognize() {
  const attachment = [...files.value].reverse().find((file) => file.id > 0)
  if (!attachment) return
  loading.value = true
  try {
    const response = await recognizeOaReceipt(attachment.id, Object.values(labels.value))
    result.value = response.fields
    resultVisible.value = true
  } finally {
    loading.value = false
  }
}

function apply() {
  const recognition = (props.field.props?.recognition ?? {}) as Record<string, unknown>
  const mappings = Array.isArray(recognition.mappings) ? recognition.mappings : []
  const patch: Record<string, unknown> = {}
  const detailRow: Record<string, unknown> = {}
  for (const raw of mappings) {
    if (!raw || typeof raw !== 'object') continue
    const mapping = raw as Record<string, unknown>
    const source = String(mapping.extractKey ?? '')
    const target = String(mapping.targetKey ?? '')
    if (!source || !target || !(source in result.value)) continue
    if (mapping.targetScope === 'detail') detailRow[target] = result.value[source]
    else patch[target] = result.value[source]
  }
  const targetDetail = String(recognition.targetDetailKey ?? '')
  if (targetDetail && Object.keys(detailRow).length) {
    const rows = props.formData[targetDetail]
    patch[targetDetail] = [...(Array.isArray(rows) ? rows : []), detailRow]
  }
  if (Array.isArray(result.value.items) && targetDetail) {
    const rows = props.formData[targetDetail]
    patch[targetDetail] = [
      ...(Array.isArray(rows) ? rows : []),
      ...(result.value.items as Record<string, unknown>[]).map((item) => ({ ...detailRow, ...item })),
    ]
  }
  const attachKey = String(recognition.attachToFieldKey ?? '')
  if (attachKey) patch[attachKey] = files.value
  emit('apply-data', patch)
  resultVisible.value = false
  ElMessage.success(t('oa.form.receiptApplied'))
}
</script>

<template>
  <div class="smart-receipt-field">
    <OaAttachmentField
      :model-value="modelValue"
      :disabled="disabled"
      :max-count="Number(field.props?.maxCount ?? 20)"
      :accept="String(field.props?.accept ?? 'image/*,.pdf')"
      @update:model-value="emit('update:modelValue', $event)"
    />
    <el-button
      v-if="!disabled && field.props?.recognition && (field.props.recognition as Record<string, unknown>).enabled !== false"
      type="primary"
      plain
      :icon="MagicStick"
      :loading="loading"
      :disabled="!files.some((file) => file.id > 0)"
      @click="recognize"
    >
      {{ t('oa.form.recognizeReceipt') }}
    </el-button>
    <el-dialog v-model="resultVisible" :title="t('oa.form.receiptResult')" width="var(--bs-layout-dialog-md)" append-to-body>
      <el-alert type="warning" :closable="false" :title="t('oa.form.receiptReview')" class="receipt-alert" />
      <el-descriptions :column="1" border>
        <el-descriptions-item v-for="(value, key) in result" :key="key" :label="String(key)">
          <pre class="receipt-value">{{ typeof value === 'object' ? JSON.stringify(value, null, 2) : value }}</pre>
        </el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <el-button @click="resultVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="apply">{{ t('oa.form.receiptApply') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.smart-receipt-field {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--bs-space-2);
  width: 100%;
}

.receipt-alert {
  margin-bottom: var(--bs-space-3);
}

.receipt-value {
  margin: 0;
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
}
</style>
