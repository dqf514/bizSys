<script setup lang="ts">
/**
 * 反馈附件上传器：**粘贴（Ctrl+V）/ 拖拽 / 点击选择**三路入口，支持图片与常见文档。
 *
 * - 粘贴监听挂在 `window` 上（截图粘贴时焦点常在正文输入框里），但**只拦截图片**，
 *   普通文本粘贴原样放行；`e.defaultPrevented` 去重，避免同页多个上传器重复上传。
 * - 上传成功即拿到附件 id，提交反馈 / 答复时随 `attachmentIds` 一起绑定；尚未绑定的
 *   截图可在提交前移除（服务端同步删除）。
 * - 已绑定的截图（编辑既有反馈时）只展示、**不提供移除** —— 后端只支持追加绑定，
 *   前端不做一个「点了没反应」的假按钮。
 */
import { computed, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  deleteFeedbackScreenshot,
  getFeedbackPolicy,
  uploadFeedbackScreenshot,
  type FeedbackAttachment,
  type FeedbackPolicy,
} from '@/api/feedback'
import { useScreenshotUrls } from '../composables/useScreenshotUrls'

const props = withDefaults(
  defineProps<{ modelValue: FeedbackAttachment[]; max?: number; disabled?: boolean }>(),
  { max: 9, disabled: false },
)

const emit = defineEmits<{
  (e: 'update:modelValue', v: FeedbackAttachment[]): void
  (e: 'busy', v: boolean): void
}>()

const { t } = useI18n()

/** 本地副本：连续上传时不能依赖 props 刷新（异步渲染会丢项） */
const local = ref<FeedbackAttachment[]>([...(props.modelValue ?? [])])
const urls = useScreenshotUrls(local)
const policy = ref<FeedbackPolicy>({ maxMb: 20, extensions: ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp', 'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md', 'csv', 'rtf'], accept: '' })
const uploading = ref(0)
const dragOver = ref(false)
const inputRef = ref<HTMLInputElement | null>(null)

const remaining = computed(() => Math.max(0, props.max - local.value.length))

watch(
  () => props.modelValue,
  (v) => {
    local.value = [...(v ?? [])]
  },
  { deep: true },
)

function extOf(name: string): string {
  return name.includes('.') ? name.split('.').pop()!.toLowerCase() : ''
}

function isImageFile(file: File): boolean {
  if (file.type && file.type.startsWith('image/')) return true
  return ['jpg', 'jpeg', 'png', 'gif', 'webp', 'bmp'].includes(extOf(file.name))
}

function isAllowed(file: File): boolean {
  if (file.type && file.type.startsWith('image/')) return true
  return policy.value.extensions.includes(extOf(file.name))
}

function isImageAttachment(att: FeedbackAttachment): boolean {
  return (att.contentType || '').startsWith('image/')
}

function pick() {
  if (props.disabled) return
  inputRef.value?.click()
}

function onFileChange(e: Event) {
  const input = e.target as HTMLInputElement
  const files = Array.from(input.files ?? [])
  input.value = ''
  void handleFiles(files)
}

function onDrop(e: DragEvent) {
  e.preventDefault()
  dragOver.value = false
  void handleFiles(Array.from(e.dataTransfer?.files ?? []))
}

function onPaste(e: ClipboardEvent) {
  if (props.disabled || e.defaultPrevented) return
  const data = e.clipboardData
  if (!data) return
  const files: File[] = []
  for (const item of Array.from(data.items ?? [])) {
    if (item.kind !== 'file') continue
    const file = item.getAsFile()
    if (file) files.push(file)
  }
  const images = files.filter(isImageFile)
  // 纯文本粘贴不拦截：否则正文输入框里粘贴文字会被吞掉
  if (!images.length) return
  e.preventDefault()
  void handleFiles(images)
}

async function handleFiles(files: File[]) {
  if (props.disabled || !files.length) return
  const picked = files.filter(isAllowed)
  if (!picked.length) {
    ElMessage.warning(t('feedback.form.badType'))
    return
  }
  const room = remaining.value
  if (room <= 0) {
    ElMessage.warning(t('feedback.form.maxCount', { n: props.max }))
    return
  }
  if (picked.length > room) ElMessage.warning(t('feedback.form.maxCount', { n: props.max }))

  for (const file of picked.slice(0, room)) {
    if (file.size > policy.value.maxMb * 1024 * 1024) {
      ElMessage.warning(t('feedback.form.tooLarge', { n: policy.value.maxMb }))
      continue
    }
    uploading.value += 1
    emit('busy', true)
    try {
      const att = await uploadFeedbackScreenshot(file)
      local.value = [...local.value, att]
      emit('update:modelValue', local.value)
    } catch {
      /* http 层已提示 */
    } finally {
      uploading.value -= 1
      if (uploading.value === 0) emit('busy', false)
    }
  }
}

async function remove(att: FeedbackAttachment) {
  const next = local.value.filter((i) => i.id !== att.id)
  local.value = next
  emit('update:modelValue', next)
  if (att.feedbackId == null && att.replyId == null) {
    try {
      await deleteFeedbackScreenshot(att.id)
    } catch {
      /* 已被绑定 / 已删除：本地已移除，忽略 */
    }
  }
}

onMounted(async () => {
  window.addEventListener('paste', onPaste)
  try {
    policy.value = await getFeedbackPolicy()
  } catch {
    /* 用默认策略（图片 + 10MB） */
  }
})

onBeforeUnmount(() => window.removeEventListener('paste', onPaste))
</script>

<template>
  <div class="fb-uploader">
    <div v-if="local.length" class="fb-uploader-list">
      <div v-for="att in local" :key="att.id" class="fb-uploader-item">
        <el-image
          v-if="isImageAttachment(att) && urls[att.id]"
          class="fb-uploader-img"
          :src="urls[att.id]"
          :alt="att.name"
          fit="cover"
        />
        <div v-else-if="isImageAttachment(att)" class="fb-uploader-img fb-uploader-empty">
          <el-icon><Picture /></el-icon>
        </div>
        <div v-else class="fb-uploader-file" :title="att.name">
          <el-icon><Document /></el-icon>
          <span class="fb-uploader-file-name">{{ att.name }}</span>
        </div>
        <button
          v-if="!props.disabled && att.feedbackId == null"
          type="button"
          class="fb-uploader-remove"
          :title="t('feedback.form.remove')"
          :aria-label="t('feedback.form.remove')"
          @click="remove(att)"
        >
          <el-icon><Close /></el-icon>
        </button>
      </div>
    </div>

    <div
      v-if="!props.disabled && local.length < props.max"
      class="fb-uploader-drop"
      :class="{ 'is-dragover': dragOver }"
      role="button"
      tabindex="0"
      @click="pick"
      @keydown.enter.prevent="pick"
      @keydown.space.prevent="pick"
      @dragover.prevent="dragOver = true"
      @dragleave.prevent="dragOver = false"
      @drop="onDrop"
    >
      <el-icon class="fb-uploader-icon"><Upload /></el-icon>
      <span class="fb-uploader-hint">{{ t('feedback.form.pasteHint') }}</span>
      <span class="fb-uploader-meta">
        {{ t('feedback.form.count', { n: local.length, max: props.max }) }} ·
        {{ t('feedback.upload.maxMb', { n: policy.maxMb }) }}
      </span>
    </div>

    <div v-if="uploading > 0" class="fb-uploader-busy">{{ t('feedback.form.uploading') }}</div>

    <input
      ref="inputRef"
      class="fb-uploader-input"
      type="file"
      :accept="policy.accept || 'image/*'"
      multiple
      @change="onFileChange"
    />
  </div>
</template>

<style scoped>
.fb-uploader {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.fb-uploader-list {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.fb-uploader-item {
  position: relative;
}

.fb-uploader-img {
  width: 88px;
  height: 88px;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
}

.fb-uploader-empty {
  display: flex;
  align-items: center;
  justify-content: center;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-lg);
}

.fb-uploader-file {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-1);
  width: 96px;
  min-height: 88px;
  padding: var(--bs-space-1);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-lg);
}

.fb-uploader-file-name {
  width: 100%;
  overflow: hidden;
  font-size: var(--bs-typography-font-size-xs);
  text-align: center;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fb-uploader-remove {
  position: absolute;
  top: -6px;
  right: -6px;
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 22px;
  height: 22px;
  padding: 0;
  border: 1px solid var(--bs-color-border-default);
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-secondary);
  cursor: pointer;
}

.fb-uploader-remove:hover {
  color: var(--bs-color-semantic-danger);
  border-color: var(--bs-color-semantic-danger);
}

.fb-uploader-drop {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 4px;
  padding: var(--bs-space-3);
  border: 1px dashed var(--bs-color-border-default);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  color: var(--bs-color-fg-muted);
  text-align: center;
  cursor: pointer;
}

.fb-uploader-drop:hover,
.fb-uploader-drop.is-dragover {
  border-color: var(--bs-color-primary);
  color: var(--bs-color-primary);
  background: var(--bs-color-brand-primary-soft);
}

.fb-uploader-icon {
  font-size: var(--bs-typography-font-size-xl);
}

.fb-uploader-hint {
  font-size: var(--bs-typography-font-size-sm);
}

.fb-uploader-meta,
.fb-uploader-busy {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.fb-uploader-input {
  display: none;
}
.fb-uploader-doc {
  display: flex;
  flex-direction: column;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-1);
  padding: var(--bs-space-1);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
  cursor: pointer;
  overflow: hidden;
}

.fb-uploader-doc-name {
  max-width: 100%;
  font-size: var(--bs-typography-font-size-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
