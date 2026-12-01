<script setup lang="ts">
import { computed, onMounted, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { Delete, Plus, Search } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaField, OaRecordSet, OaRecordValue } from '@/api/types'
import { deleteOaRecord, getOaRecordSetRecords, saveOaRecord } from '@/api/oa'

const props = withDefaults(defineProps<{ field: OaField; modelValue?: unknown; disabled?: boolean }>(), {
  disabled: false,
})
const emit = defineEmits<{ 'update:modelValue': [OaRecordValue] }>()
const { t } = useI18n()
const loading = ref(false)
const saving = ref(false)
const keyword = ref('')
const columns = ref<OaRecordSet['columns']>([])
const records = ref<OaRecordValue[]>([])
const dataScope = ref<'mixed' | 'company' | 'personal'>('mixed')
const code = computed(() => String(props.field.props?.recordSetCode ?? ''))
const current = computed<OaRecordValue>(() => {
  const value = props.modelValue
  return value && typeof value === 'object' && !Array.isArray(value)
    ? (value as OaRecordValue)
    : { data: {} }
})
const filteredRecords = computed(() => {
  const labelKey = String(props.field.props?.labelField ?? columns.value[0]?.key ?? '')
  const q = keyword.value.trim().toLowerCase()
  if (!q) return records.value
  return records.value.filter((record) => String(record.data[labelKey] ?? record.label ?? '').toLowerCase().includes(q))
})
const canSave = computed(
  () => !props.disabled && dataScope.value !== 'company' && Object.values(current.value.data).some((v) => String(v ?? '').trim()),
)

async function load() {
  if (!code.value) return
  loading.value = true
  try {
    const result = await getOaRecordSetRecords(
      code.value,
      props.field.props?.showCompanyRecords !== false,
      props.field.props?.showPersonalRecords !== false,
    )
    columns.value = result.columns
    records.value = result.records
    dataScope.value = result.dataScope
  } finally {
    loading.value = false
  }
}

onMounted(load)
watch(code, load)

function patch(key: string, value: unknown) {
  emit('update:modelValue', { ...current.value, data: { ...current.value.data, [key]: value } })
}

function choose(rowCode: string) {
  const record = records.value.find((item) => item.rowCode === rowCode)
  if (record) emit('update:modelValue', { ...record, data: { ...record.data } })
}

async function save() {
  saving.value = true
  try {
    const saved = await saveOaRecord(code.value, current.value)
    emit('update:modelValue', saved)
    ElMessage.success(t('oa.form.recordSaved'))
    await load()
  } finally {
    saving.value = false
  }
}

async function remove() {
  if (!current.value.id || current.value.source !== 'personal') return
  await deleteOaRecord(current.value.id)
  emit('update:modelValue', { data: {} })
  ElMessage.success(t('common.message.deleteSuccess'))
  await load()
}
</script>

<template>
  <div class="record-set-field" v-loading="loading">
    <div class="record-set-picker">
      <el-select
        :model-value="current.rowCode ?? ''"
        filterable
        clearable
        :disabled="disabled"
        :placeholder="t('oa.form.recordPick')"
        @update:model-value="choose(String($event ?? ''))"
        @visible-change="keyword = ''"
      >
        <template #header>
          <el-input v-model="keyword" :prefix-icon="Search" :placeholder="t('common.form.placeholderSearch')" />
        </template>
        <el-option v-for="record in filteredRecords" :key="record.rowCode" :value="record.rowCode!" :label="record.label ?? record.rowCode">
          <span>{{ record.label ?? record.rowCode }}</span>
          <el-tag size="small" effect="plain">{{ t(`oa.form.recordSource.${record.source}`) }}</el-tag>
        </el-option>
      </el-select>
      <el-button v-if="canSave" :icon="Plus" :loading="saving" @click="save">{{ t('oa.form.recordSave') }}</el-button>
      <el-button
        v-if="!disabled && current.id && current.source === 'personal'"
        :icon="Delete"
        type="danger"
        plain
        @click="remove"
      >
        {{ t('common.action.delete') }}
      </el-button>
    </div>
    <div class="record-set-grid">
      <el-form-item v-for="column in columns" :key="column.key" :label="column.label">
        <el-input
          :model-value="String(current.data[column.key] ?? '')"
          :disabled="disabled"
          @update:model-value="patch(column.key, $event)"
        />
      </el-form-item>
    </div>
  </div>
</template>

<style scoped>
.record-set-field,
.record-set-picker {
  width: 100%;
}

.record-set-picker {
  display: flex;
  gap: var(--bs-space-2);
  align-items: flex-start;
}

.record-set-picker .el-select {
  flex: 1;
}

.record-set-picker .el-button + .el-button {
  margin-left: 0;
}

.record-set-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 0 var(--bs-space-3);
  margin-top: var(--bs-space-2);
}

@media (max-width: 767px) {
  .record-set-grid {
    grid-template-columns: 1fr;
  }

  .record-set-picker {
    flex-wrap: wrap;
  }
}
</style>
