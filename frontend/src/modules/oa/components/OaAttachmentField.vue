<script setup lang="ts">
import { computed, onBeforeUnmount, onMounted, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { Delete, Download, Upload, View } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import type { OaAttachmentFile } from '@/api/types'
import {
  deleteOaAttachment,
  downloadOaAttachment,
  getOaAttachmentBlob,
  getOaAttachmentPolicy,
  uploadOaAttachment,
} from '@/api/oa'

const props = withDefaults(
  defineProps<{
    modelValue?: unknown
    disabled?: boolean
    imageOnly?: boolean
    maxCount?: number
    accept?: string
  }>(),
  { disabled: false, imageOnly: false, maxCount: 20, accept: '' },
)
const emit = defineEmits<{ 'update:modelValue': [OaAttachmentFile[]] }>()
const { t } = useI18n()
const inputRef = ref<HTMLInputElement>()
const uploading = ref(false)
const removingId = ref<number | null>(null)
const policy = ref<{ maxMb: number; extensions: string[]; accept: string } | null>(null)
const previewVisible = ref(false)
const previewUrl = ref('')
const previewName = ref('')
const previewKind = ref<'image' | 'pdf' | ''>('')
let objectUrl = ''

const files = computed<OaAttachmentFile[]>(() => {
  if (!Array.isArray(props.modelValue)) return []
  return props.modelValue.flatMap((item, index) => {
    if (item && typeof item === 'object' && typeof (item as OaAttachmentFile).id === 'number') {
      return [item as OaAttachmentFile]
    }
    if (typeof item === 'string' && item) {
      return [{ id: -index - 1, name: item.split('/').pop() || item, url: item }]
    }
    return []
  })
})
const accept = computed(() => props.accept || (props.imageOnly ? 'image/*' : policy.value?.accept))
const canAdd = computed(() => !props.disabled && files.value.length < props.maxCount)

onMounted(async () => {
  try {
    policy.value = await getOaAttachmentPolicy()
  } catch {
    policy.value = null
  }
})

onBeforeUnmount(() => {
  if (objectUrl) URL.revokeObjectURL(objectUrl)
})

function pick() {
  if (canAdd.value) inputRef.value?.click()
}

function validate(file: File): string | null {
  const ext = file.name.includes('.') ? file.name.split('.').pop()!.toLowerCase() : ''
  if (props.imageOnly && !file.type.startsWith('image/')) return t('oa.form.imageOnly')
  if (policy.value && !policy.value.extensions.includes(ext)) {
    return t('oa.form.invalidAttachmentType', { extensions: policy.value.extensions.join(', ') })
  }
  if (policy.value && file.size > policy.value.maxMb * 1024 * 1024) {
    return t('oa.form.attachmentTooLarge', { max: policy.value.maxMb })
  }
  return null
}

async function onChange(event: Event) {
  const input = event.target as HTMLInputElement
  if (props.disabled) {
    input.value = ''
    return
  }
  const selected = Array.from(input.files ?? [])
  input.value = ''
  if (!selected.length) return
  const available = props.maxCount - files.value.length
  if (selected.length > available) {
    ElMessage.warning(t('oa.form.attachmentLimit', { count: props.maxCount }))
    return
  }
  uploading.value = true
  try {
    for (const file of selected) {
      const error = validate(file)
      if (error) {
        ElMessage.warning(error)
        continue
      }
      const uploaded = await uploadOaAttachment(file, props.imageOnly)
      emit('update:modelValue', [...files.value.filter((item) => item.id > 0), uploaded])
    }
  } finally {
    uploading.value = false
  }
}

async function remove(file: OaAttachmentFile) {
  removingId.value = file.id
  try {
    if (file.id > 0 && !file.instanceId) await deleteOaAttachment(file.id)
    emit('update:modelValue', files.value.filter((item) => item !== file && item.id > 0))
  } finally {
    removingId.value = null
  }
}

async function downloadFile(file: OaAttachmentFile) {
  if (file.id < 0) {
    window.open(file.url, '_blank', 'noopener')
    return
  }
  await downloadOaAttachment(file)
}

async function openPreview(file: OaAttachmentFile) {
  if (file.id < 0) {
    window.open(file.url, '_blank', 'noopener')
    return
  }
  const type = file.contentType ?? ''
  if (!type.startsWith('image/') && type !== 'application/pdf') {
    await downloadOaAttachment(file)
    return
  }
  const blob = await getOaAttachmentBlob(file.id)
  if (objectUrl) URL.revokeObjectURL(objectUrl)
  objectUrl = URL.createObjectURL(blob)
  previewUrl.value = objectUrl
  previewName.value = file.name
  previewKind.value = type === 'application/pdf' ? 'pdf' : 'image'
  previewVisible.value = true
}

function formatSize(size?: number) {
  if (!size) return ''
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / 1024 / 1024).toFixed(1)} MB`
}
</script>

<template>
  <div class="oa-attachment-field">
    <input
      ref="inputRef"
      type="file"
      class="oa-attachment-input"
      :accept="accept"
      :multiple="maxCount !== 1"
      @change="onChange"
    />
    <el-button v-if="canAdd" :icon="Upload" :loading="uploading" @click="pick">
      {{ t('common.action.upload') }}
    </el-button>
    <span class="oa-attachment-count">{{ files.length }} / {{ maxCount }}</span>
    <div v-if="policy && canAdd" class="oa-attachment-hint">
      {{ t('oa.form.attachmentPolicy', { max: policy.maxMb, extensions: policy.extensions.join(', ') }) }}
    </div>
    <ul v-if="files.length" class="oa-attachment-list">
      <li v-for="file in files" :key="`${file.id}-${file.name}`" class="oa-attachment-row">
        <span class="oa-attachment-name" :title="file.name">{{ file.name }}</span>
        <span class="oa-attachment-size">{{ formatSize(file.size) }}</span>
        <el-button link type="primary" :icon="View" :aria-label="t('common.action.preview')" @click="openPreview(file)" />
        <el-button link type="primary" :icon="Download" :aria-label="t('common.action.download')" @click="downloadFile(file)" />
        <el-button
          v-if="!disabled"
          link
          type="danger"
          :icon="Delete"
          :loading="removingId === file.id"
          :aria-label="t('common.action.delete')"
          @click="remove(file)"
        />
      </li>
    </ul>
    <el-dialog v-model="previewVisible" :title="previewName" width="var(--bs-layout-dialog-lg)" append-to-body>
      <img v-if="previewKind === 'image'" :src="previewUrl" :alt="previewName" class="oa-attachment-preview" />
      <iframe v-else-if="previewKind === 'pdf'" :src="previewUrl" :title="previewName" class="oa-attachment-pdf" />
    </el-dialog>
  </div>
</template>

<style scoped>
.oa-attachment-field {
  width: 100%;
  min-width: 0;
}

.oa-attachment-input {
  display: none;
}

.oa-attachment-count,
.oa-attachment-hint,
.oa-attachment-size {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.oa-attachment-count {
  margin-left: var(--bs-space-2);
}

.oa-attachment-hint {
  margin-top: var(--bs-space-1);
  line-height: 1.5;
}

.oa-attachment-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-1);
  width: 100%;
  padding: 0;
  margin: var(--bs-space-2) 0 0;
  list-style: none;
}

.oa-attachment-row {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
  min-width: 0;
  padding: var(--bs-space-1) var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-lighter);
}

.oa-attachment-name {
  flex: 1;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.oa-attachment-preview {
  display: block;
  max-width: 100%;
  max-height: 70vh;
  margin: auto;
}

.oa-attachment-pdf {
  width: 100%;
  height: 70vh;
  border: 0;
}
</style>
