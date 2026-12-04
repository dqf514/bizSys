<script setup lang="ts">
/**
 * 设备预警处理弹窗（B6）。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出。处理表单与提交逻辑归本组件，
 * 父组件只负责显隐（`v-model:visible`）、传入待处理预警（`row`）
 * 以及在 `saved` 之后刷新预警列表。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { handleEquipmentAlert } from '@/api/asset'
import type { EquipmentAlert } from '@/api/asset'

defineOptions({ name: 'EquipmentAlertHandleDialog' })

const props = defineProps<{
  visible: boolean
  row: EquipmentAlert | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

const visible = computed({
  get: () => props.visible,
  set: (v: boolean) => emit('update:visible', v),
})

const HANDLE_STATUS_OPTIONS = ['processing', 'closed'] as const

function handleStatusOptions() {
  return HANDLE_STATUS_OPTIONS.map((s) => ({
    value: s,
    label: t(`asset.equipment.alert.statusOptions.${s}`),
  }))
}

const handleSaving = ref(false)
const handleForm = reactive({ status: 'processing', handleResult: '' })

/** 打开时重置处理表单，与原页面内联逻辑同序 */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    Object.assign(handleForm, { status: 'processing', handleResult: '' })
  },
)

async function submitHandle() {
  if (!props.row) return
  handleSaving.value = true
  try {
    await handleEquipmentAlert(props.row.id, { ...handleForm })
    ElMessage.success(t('asset.equipment.message.handleSuccess'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  } finally {
    handleSaving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="t('asset.equipment.alert.handleTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <el-form :model="handleForm" label-width="110px">
      <el-form-item :label="t('asset.equipment.name')">
        {{ props.row?.equipmentName || '-' }}
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.ruleType')">
        {{ props.row?.ruleTypeText || '-' }}
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.status')">
        <el-radio-group v-model="handleForm.status">
          <el-radio v-for="o in handleStatusOptions()" :key="o.value" :value="o.value">
            {{ o.label }}
          </el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.handleResult')">
        <el-input
          v-model="handleForm.handleResult"
          type="textarea"
          :rows="3"
          :maxlength="500"
          :placeholder="t('asset.equipment.alert.handleResultPlaceholder')"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="handleSaving" @click="submitHandle">
        {{ t('common.action.confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>
