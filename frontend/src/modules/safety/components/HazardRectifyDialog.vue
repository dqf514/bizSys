<script setup lang="ts">
/** 安全巡检 · 隐患整改弹窗。 */
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { rectifySafetyHazard, type SafetyHazard } from '@/api/safety'

defineOptions({ name: 'HazardRectifyDialog' })

const props = defineProps<{
  visible: boolean
  target: SafetyHazard | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

const form = ref({ measure: '' })

/** 打开时按目标隐患回填整改措施（与重构前父组件 `openRectify` 等价） */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    form.value = { measure: props.target?.measure || '' }
  },
)

async function submitRectify() {
  const target = props.target
  if (!target) return
  if (!String(form.value.measure || '').trim()) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  try {
    await rectifySafetyHazard(target.id, { measure: form.value.measure.trim() })
    ElMessage.success(t('common.message.submitSuccess'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    width="var(--bs-layout-dialog-sm)"
    :title="t('safety.hazard.rectifyTitle')"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-alert :title="t('safety.hazard.rectifyTip')" type="info" :closable="false" show-icon />
    <el-form label-position="top">
      <el-form-item :label="t('safety.hazard.measure')" required>
        <el-input
          v-model="form.measure"
          type="textarea"
          :rows="4"
          :placeholder="t('safety.hazard.placeholderMeasure')"
          :maxlength="500"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitRectify">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
