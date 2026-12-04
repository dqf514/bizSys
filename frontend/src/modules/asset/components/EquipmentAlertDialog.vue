<script setup lang="ts">
/**
 * 设备预警登记弹窗（B6）。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出。表单状态与提交逻辑归本组件，
 * 父组件只负责显隐（`v-model:visible`）与在 `saved` 之后刷新预警列表。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { createEquipmentAlert } from '@/api/asset'

defineOptions({ name: 'EquipmentAlertDialog' })

const props = defineProps<{
  visible: boolean
  equipmentOptions: { value: number; label: string }[]
  ruleOptions: { value: string; label: string }[]
  levelOptions: { value: string; label: string }[]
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

const alertSaving = ref(false)

const alertForm = reactive({
  equipmentId: null as number | null,
  ruleType: 'status_abnormal',
  level: 'warning',
  title: '',
  content: '',
  remark: '',
})

/** 打开时重置，与原页面内联逻辑同序 */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    Object.assign(alertForm, {
      equipmentId: null,
      ruleType: 'status_abnormal',
      level: 'warning',
      title: '',
      content: '',
      remark: '',
    })
  },
)

async function submitAlert() {
  const equipmentId = alertForm.equipmentId
  if (!equipmentId) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  alertSaving.value = true
  try {
    await createEquipmentAlert({ ...alertForm, equipmentId })
    ElMessage.success(t('asset.equipment.message.registerSuccess'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  } finally {
    alertSaving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="t('asset.equipment.alert.registerTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <el-form :model="alertForm" label-width="110px">
      <el-form-item :label="t('asset.equipment.name')" required>
        <el-select v-model="alertForm.equipmentId" filterable style="width: 100%">
          <el-option
            v-for="o in props.equipmentOptions"
            :key="o.value"
            :label="o.label"
            :value="o.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.ruleType')">
        <el-select v-model="alertForm.ruleType" style="width: 100%">
          <el-option
            v-for="o in props.ruleOptions"
            :key="o.value"
            :label="o.label"
            :value="o.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.level')">
        <el-select v-model="alertForm.level" style="width: 100%">
          <el-option
            v-for="o in props.levelOptions"
            :key="o.value"
            :label="o.label"
            :value="o.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.title')">
        <el-input v-model="alertForm.title" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t('asset.equipment.alert.content')">
        <el-input v-model="alertForm.content" type="textarea" :rows="3" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="alertSaving" @click="submitAlert">
        {{ t('common.action.confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>
