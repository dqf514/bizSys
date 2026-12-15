<script setup lang="ts">
/**
 * 答复编辑器：回复类型 + 说明 + 截图（同样支持粘贴）。
 *
 * 开发者可发「已修复 / 已排期 / 不予处理 / 内部备注」等类型，并可同时把状态推到指定位置；
 * 提交人只能「补充说明」。能力完全由后端下发的 `canReplyAsDev` / `canViewInternal` 决定，
 * 前端不自己判权限（判了也只是 UI 假象，真正的拦截在服务端）。
 */
import { computed, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  replyFeedback,
  type FeedbackAttachment,
  type FeedbackItem,
  type FeedbackReply,
  type FeedbackReplyKind,
  type FeedbackStatus,
} from '@/api/feedback'
import ScreenshotUploader from './ScreenshotUploader.vue'
import { useFeedbackLabels } from '../composables/useFeedbackLabels'

const props = defineProps<{
  feedback: FeedbackItem
  canReplyAsDev: boolean
  canViewInternal: boolean
}>()

const emit = defineEmits<{
  (e: 'posted', payload: { reply: FeedbackReply; feedback: FeedbackItem }): void
}>()

const { t } = useI18n()
const { replyKindOptions, statusOptions } = useFeedbackLabels()

const kind = ref<FeedbackReplyKind>('comment')
const content = ref('')
const nextStatus = ref('')
const attachments = ref<FeedbackAttachment[]>([])
const uploading = ref(false)
const busy = ref(false)

const kindOptions = computed(() => {
  const usable = replyKindOptions.value.filter(
    (o) => o.value !== 'verify' && o.value !== 'reopen',
  )
  if (props.canReplyAsDev) {
    return props.canViewInternal ? usable : usable.filter((o) => o.value !== 'internal')
  }
  return usable.filter((o) => o.value === 'comment')
})

/** 内部备注不流转状态；非开发者没有流转能力 */
const showNextStatus = computed(() => props.canReplyAsDev && kind.value !== 'internal')

// 内部备注不流转状态：切到它时把「同时流转到」清掉
watch(kind, (v) => {
  if (v === 'internal') nextStatus.value = ''
})

async function submit() {
  if (uploading.value) {
    ElMessage.warning(t('feedback.form.uploading'))
    return
  }
  if (!content.value.trim()) {
    ElMessage.warning(t('feedback.reply.needContent'))
    return
  }
  busy.value = true
  try {
    const res = await replyFeedback(props.feedback.id, {
      kind: kind.value,
      content: content.value.trim(),
      attachmentIds: attachments.value.map((a) => a.id),
      nextStatus: showNextStatus.value ? nextStatus.value : '',
    })
    ElMessage.success(t('feedback.reply.submitted'))
    content.value = ''
    nextStatus.value = ''
    attachments.value = []
    emit('posted', res)
  } catch {
    /* http 层已提示（含 66002 / 66003） */
  } finally {
    busy.value = false
  }
}

const nextStatusOptions = computed(() => [
  { value: '', label: t('feedback.reply.nextStatusAuto') },
  { value: 'none', label: t('feedback.reply.nextStatusNone') },
  // 关闭需由提交人确认解决（0.56.0），开发者不能直接选择 closed
  ...statusOptions.value
    .filter((o) => o.value !== 'closed')
    .map((o) => ({ value: o.value as FeedbackStatus, label: o.label })),
])
</script>

<template>
  <el-card shadow="never" class="fb-reply-editor">
    <template #header>
      <span class="fb-card-title">{{ t('feedback.reply.title') }}</span>
    </template>

    <el-form label-position="top" @submit.prevent>
      <el-form-item v-if="props.canReplyAsDev" :label="t('feedback.reply.kind')">
        <el-radio-group v-model="kind">
          <el-radio-button v-for="opt in kindOptions" :key="opt.value" :value="opt.value">
            {{ opt.label }}
          </el-radio-button>
        </el-radio-group>
      </el-form-item>

      <el-alert
        v-if="kind === 'internal'"
        type="info"
        :title="t('feedback.reply.internalTip')"
        :closable="false"
        class="fb-reply-tip"
      />

      <el-form-item :label="t('feedback.reply.content')" required>
        <el-input
          v-model="content"
          type="textarea"
          :rows="4"
          maxlength="20000"
          :placeholder="t('feedback.reply.contentPlaceholder')"
        />
      </el-form-item>

      <el-form-item :label="t('feedback.form.screenshots')">
        <ScreenshotUploader v-model="attachments" @busy="uploading = $event" />
      </el-form-item>

      <el-form-item v-if="showNextStatus" :label="t('feedback.reply.nextStatus')">
        <el-select v-model="nextStatus" class="fb-reply-status">
          <el-option v-for="opt in nextStatusOptions" :key="opt.value || 'auto'" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>

      <el-button type="primary" :loading="busy" :disabled="uploading" @click="submit">
        {{ t('feedback.reply.submit') }}
      </el-button>
    </el-form>
  </el-card>
</template>

<style scoped>
.fb-card-title {
  font-weight: 600;
}

.fb-reply-tip {
  margin-bottom: var(--bs-space-2);
}

.fb-reply-status {
  max-width: var(--bs-layout-field-max-width);
  width: 100%;
}
</style>
