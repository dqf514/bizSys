<script setup lang="ts">
/**
 * 数模文件上传（模型中心 0.36.0）。
 *
 * 只把文件挂到**已建好的草稿版本行**上（`POST /digitalasset/asset-files/upload`）——
 * 已确认 / 已冻结的版本由后端拒绝，这里不做前置判断之外的状态机逻辑。
 * 大小 / 校验和 / 文件名由后端回填，前端不自己算。
 */
import { ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { uploadAssetFile } from '@/api/digitalasset'
import type { LedgerRow } from '@/api/types'

defineOptions({ name: 'AssetFileUpload' })

const props = defineProps<{
  modelValue: boolean
  assetId: string
  revisionNo: string
}>()

const emit = defineEmits<{
  (e: 'update:modelValue', v: boolean): void
  (e: 'success', row: LedgerRow): void
}>()

const NS = 'digitalasset.assetFile.upload'
const { t } = useI18n()

const inputRef = ref<HTMLInputElement>()
const file = ref<File | null>(null)
const uploading = ref(false)

function close() {
  file.value = null
  emit('update:modelValue', false)
}

function pick() {
  inputRef.value?.click()
}

function onFile(e: Event) {
  const input = e.target as HTMLInputElement
  file.value = input.files?.[0] ?? null
  input.value = ''
}

async function submit() {
  if (!file.value) {
    ElMessage.warning(t(`${NS}.noFile`))
    return
  }
  uploading.value = true
  try {
    const row = await uploadAssetFile(file.value, props.assetId, props.revisionNo)
    ElMessage.success(t('common.message.operationSuccess'))
    emit('success', row)
    close()
  } catch {
    /* http 已提示（格式 / 大小 / 状态不符都由后端给文案） */
  } finally {
    uploading.value = false
  }
}
</script>

<template>
  <el-dialog
    :model-value="props.modelValue"
    :title="t(`${NS}.title`)"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    @update:model-value="emit('update:modelValue', $event)"
  >
    <el-alert :title="t(`${NS}.hint`)" type="info" :closable="false" class="upload-hint" />

    <div class="upload-row">
      <input ref="inputRef" type="file" class="upload-input" @change="onFile" />
      <el-button @click="pick">{{ t('common.action.select') }}</el-button>
      <span class="upload-name">{{ file?.name || '-' }}</span>
    </div>

    <template #footer>
      <el-button :disabled="uploading" @click="close">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="uploading" @click="submit">
        {{ t('common.action.upload') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.upload-hint {
  margin-bottom: var(--bs-space-3);
}

.upload-row {
  display: flex;
  gap: var(--bs-space-2);
  align-items: center;
}

.upload-input {
  display: none;
}

.upload-name {
  overflow: hidden;
  color: var(--bs-color-fg-muted);
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
