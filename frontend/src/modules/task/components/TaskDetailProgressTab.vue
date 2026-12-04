<script setup lang="ts">
/** 任务详情「拍照记进度」页签：进度列表 + AI 草稿 → 人工确认落库弹窗。 */
import { onUnmounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { addTaskProgress, aiAnalyzeTaskPhoto } from '@/api/ai'
import { http } from '@/api/http'
import { useAiCapabilities } from '@/composables/useAiCapabilities'
import type { TaskProgressLogItem } from '@/api/types'

defineOptions({ name: 'TaskDetailProgressTab' })

const props = defineProps<{
  taskId: number
  logs: TaskProgressLogItem[]
  loading: boolean
  status: string
}>()

const emit = defineEmits<{
  /** 进度记录落库成功后触发，外层刷新进度列表 */
  (e: 'reload'): void
}>()

const { t } = useI18n()

const aiCaps = useAiCapabilities()

const photoVisible = ref(false)
const photoAnalyzing = ref(false)
const photoSaving = ref(false)
const photoManual = ref(false)
const photoPreviewUrl = ref('')
const photoForm = reactive({ percent: 0, note: '', imagePath: '' })
const photoFileInput = ref<HTMLInputElement | null>(null)

function resetPhotoDialog(manual: boolean) {
  photoManual.value = manual
  photoForm.percent = 0
  photoForm.note = ''
  photoForm.imagePath = ''
  if (photoPreviewUrl.value) {
    URL.revokeObjectURL(photoPreviewUrl.value)
    photoPreviewUrl.value = ''
  }
  photoVisible.value = true
}

async function openPhotoAi() {
  await aiCaps.ensureLoaded()
  if (!aiCaps.featureOn('task_photo')) {
    ElMessage.warning(t(aiCaps.caps.value.enabled ? 'ai.common.featureDisabled' : 'ai.common.notConfigured'))
    return
  }
  resetPhotoDialog(false)
  photoFileInput.value?.click()
}

async function onPhotoFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const file = input.files?.[0]
  input.value = ''
  if (!file) return
  if (photoPreviewUrl.value) URL.revokeObjectURL(photoPreviewUrl.value)
  photoPreviewUrl.value = URL.createObjectURL(file)
  photoAnalyzing.value = true
  try {
    const draft = await aiAnalyzeTaskPhoto(props.taskId, file)
    photoForm.percent = draft.percent
    photoForm.note = draft.note
    photoForm.imagePath = draft.imagePath
  } catch {
    /* http notifies；照片已上传可手工填写 */
  } finally {
    photoAnalyzing.value = false
  }
}

async function confirmProgress() {
  photoSaving.value = true
  try {
    await addTaskProgress(props.taskId, {
      percent: photoForm.percent,
      note: photoForm.note,
      imagePath: photoForm.imagePath || undefined,
      source: photoManual.value ? 'manual' : 'ai',
    })
    ElMessage.success(t('common.message.saveSuccess'))
    photoVisible.value = false
    emit('reload')
  } catch {
    /* http notifies */
  } finally {
    photoSaving.value = false
  }
}

async function viewProgressImage(logId: number) {
  const resp = await http.request({ url: `/task/progress-images/${logId}`, method: 'get', responseType: 'blob' })
  window.open(URL.createObjectURL(resp.data as Blob), '_blank')
}

onUnmounted(() => {
  if (photoPreviewUrl.value) URL.revokeObjectURL(photoPreviewUrl.value)
})
</script>

<template>
  <div v-if="props.status === 'in_progress'" class="tab-toolbar">
    <el-button v-permission="'task:edit'" size="small" @click="resetPhotoDialog(true)">
      {{ t('ai.taskPhoto.manual') }}
    </el-button>
    <el-button v-permission="'task:edit'" size="small" type="primary" plain @click="openPhotoAi">
      {{ t('ai.taskPhoto.button') }}
    </el-button>
  </div>
  <el-table v-loading="props.loading" :data="props.logs" border stripe size="small">
    <el-table-column :label="t('ai.taskPhoto.percent')" prop="percent" width="110" align="right">
      <template #default="{ row }">{{ row.percent }}%</template>
    </el-table-column>
    <el-table-column :label="t('ai.taskPhoto.note')" prop="note" min-width="220" show-overflow-tooltip />
    <el-table-column :label="t('ai.taskPhoto.source')" width="90" align="center">
      <template #default="{ row }">
        <el-tag :type="row.source === 'ai' ? 'primary' : 'info'" size="small">
          {{ row.source === 'ai' ? t('ai.taskPhoto.sourceAi') : t('ai.taskPhoto.sourceManual') }}
        </el-tag>
      </template>
    </el-table-column>
    <el-table-column :label="t('task.task.logOperator')" prop="operatorName" width="110" />
    <el-table-column :label="t('task.task.logTime')" prop="createTime" width="160" />
    <el-table-column :label="t('common.action.operate')" width="110" fixed="right" align="center" header-align="center">
      <template #default="{ row }">
        <el-button
          v-if="row.imagePath"
          size="small"
          link
          type="primary"
          @click="viewProgressImage(row.id)"
        >
          {{ t('ai.taskPhoto.viewImage') }}
        </el-button>
        <span v-else>-</span>
      </template>
    </el-table-column>
    <template #empty>{{ t('ai.taskPhoto.empty') }}</template>
  </el-table>

  <!-- 拍照记进度 -->
  <input
    ref="photoFileInput"
    type="file"
    accept=".jpg,.jpeg,.png"
    style="display: none"
    @change="onPhotoFileChange"
  />
  <el-dialog
    v-model="photoVisible"
    :title="photoManual ? t('ai.taskPhoto.manual') : t('ai.taskPhoto.dialogTitle')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <div v-loading="photoAnalyzing">
      <el-alert
        v-if="!photoManual"
        type="info"
        :closable="false"
        :title="photoAnalyzing ? t('ai.taskPhoto.analyzing') : t('ai.common.aiDraftTip')"
        class="photo-tip"
      />
      <div v-if="photoPreviewUrl" class="photo-preview">
        <img :src="photoPreviewUrl" alt="" class="photo-preview-img" />
      </div>
      <el-form label-width="110px">
        <el-form-item :label="t('ai.taskPhoto.percent')">
          <el-input-number v-model="photoForm.percent" :min="0" :max="100" />
        </el-form-item>
        <el-form-item :label="t('ai.taskPhoto.note')">
          <el-input v-model="photoForm.note" type="textarea" :rows="4" maxlength="2000" />
        </el-form-item>
      </el-form>
    </div>
    <template #footer>
      <el-button @click="photoVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="photoSaving" :disabled="photoAnalyzing" @click="confirmProgress">
        {{ t('ai.taskPhoto.confirm') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.photo-tip {
  margin-bottom: var(--bs-space-3);
}

.photo-preview {
  margin-bottom: var(--bs-space-3);
  text-align: center;
}

.photo-preview-img {
  max-width: 100%;
  max-height: 240px;
  border-radius: var(--bs-radius-md);
}
</style>
