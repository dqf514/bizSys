<script setup lang="ts">
/**
 * 能耗登记弹窗（B6）。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出。表单状态与提交逻辑归本组件，
 * 父组件只负责显隐（`v-model:visible`）、传入预选设备（`equipmentId`）
 * 以及在 `saved` 之后刷新能耗与台账列表。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { createEquipmentMetric } from '@/api/asset'

defineOptions({ name: 'EquipmentMetricDialog' })

const props = defineProps<{
  visible: boolean
  equipmentId: number | null
  equipmentOptions: { value: number; label: string }[]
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

const SHIFT_OPTIONS = ['morning', 'day', 'night'] as const
const SOURCE_OPTIONS = ['manual', 'schedule'] as const

function shiftOptions() {
  return SHIFT_OPTIONS.map((s) => ({
    value: s,
    label: t(`asset.equipment.metric.shiftOptions.${s}`),
  }))
}

function sourceOptions() {
  return SOURCE_OPTIONS.map((s) => ({
    value: s,
    label: t(`asset.equipment.metric.sourceOptions.${s}`),
  }))
}

const metricSaving = ref(false)

const metricForm = reactive({
  equipmentId: null as number | null,
  statDate: '',
  shift: 'day',
  runHours: 0,
  downtimeHours: 0,
  energy: 0,
  outputQty: 0,
  source: 'manual',
  remark: '',
})

/** 打开时（父组件同时置 `equipmentId` 与 `visible`）重置，与原页面内联逻辑同序 */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    Object.assign(metricForm, {
      equipmentId: props.equipmentId ?? null,
      statDate: '',
      shift: 'day',
      runHours: 0,
      downtimeHours: 0,
      energy: 0,
      outputQty: 0,
      source: 'manual',
      remark: '',
    })
  },
)

async function submitMetric() {
  const equipmentId = metricForm.equipmentId
  if (!equipmentId) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  metricSaving.value = true
  try {
    await createEquipmentMetric({ ...metricForm, equipmentId })
    ElMessage.success(t('common.message.saveSuccess'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  } finally {
    metricSaving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="t('asset.equipment.metric.register')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <el-alert :title="t('asset.equipment.metric.registerTip')" type="info" :closable="false" />
    <el-form :model="metricForm" label-width="110px" style="margin-top: var(--bs-space-3)">
      <el-form-item :label="t('asset.equipment.name')" required>
        <el-select v-model="metricForm.equipmentId" filterable style="width: 100%">
          <el-option
            v-for="o in props.equipmentOptions"
            :key="o.value"
            :label="o.label"
            :value="o.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.statDate')">
        <el-date-picker
          v-model="metricForm.statDate"
          type="date"
          value-format="YYYY-MM-DD"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.shift')">
        <el-select v-model="metricForm.shift" style="width: 100%">
          <el-option v-for="o in shiftOptions()" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.runHours')">
        <el-input-number
          v-model="metricForm.runHours"
          :min="0"
          :precision="2"
          :controls="false"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.downtimeHours')">
        <el-input-number
          v-model="metricForm.downtimeHours"
          :min="0"
          :precision="2"
          :controls="false"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.energy')">
        <el-input-number
          v-model="metricForm.energy"
          :min="0"
          :precision="2"
          :controls="false"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.outputQty')">
        <el-input-number
          v-model="metricForm.outputQty"
          :min="0"
          :precision="2"
          :controls="false"
          style="width: 100%"
        />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.metric.source')">
        <el-select v-model="metricForm.source" style="width: 100%">
          <el-option v-for="o in sourceOptions()" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="metricForm.remark" type="textarea" :rows="2" :maxlength="255" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="metricSaving" @click="submitMetric">
        {{ t('common.action.confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>
