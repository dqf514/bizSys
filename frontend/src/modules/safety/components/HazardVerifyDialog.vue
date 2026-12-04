<script setup lang="ts">
/** 安全巡检 · 隐患验证弹窗。 */
import { ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { verifySafetyHazard, type SafetyHazard } from '@/api/safety'

defineOptions({ name: 'HazardVerifyDialog' })

const props = defineProps<{
  visible: boolean
  target: SafetyHazard | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

const form = ref<{ verify_result: string; pass: boolean }>({ verify_result: '', pass: true })

/** 打开时按目标隐患回填验证结论（与重构前父组件 `openVerify` 等价） */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    form.value = { verify_result: props.target?.verifyResult || '', pass: true }
  },
)

async function submitVerify() {
  const target = props.target
  if (!target) return
  try {
    await verifySafetyHazard(target.id, {
      verifyResult: form.value.verify_result,
      pass: form.value.pass,
    })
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
    :title="t('safety.hazard.verifyTitle')"
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item :label="t('safety.hazard.verifyResult')">
        <el-input
          v-model="form.verify_result"
          type="textarea"
          :rows="3"
          :placeholder="t('safety.hazard.placeholderVerify')"
          :maxlength="500"
        />
      </el-form-item>
      <el-form-item :label="t('common.status.approved')">
        <el-radio-group v-model="form.pass">
          <el-radio :value="true">{{ t('safety.hazard.pass') }}</el-radio>
          <el-radio :value="false">{{ t('safety.hazard.notPass') }}</el-radio>
        </el-radio-group>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="submitVerify">{{ t('common.action.confirm') }}</el-button>
    </template>
  </el-dialog>
</template>
