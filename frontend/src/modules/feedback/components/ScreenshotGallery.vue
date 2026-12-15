<script setup lang="ts">
/**
 * 反馈截图墙：缩略图 + 点击放大（`el-image` 自带灯箱，`preview-teleported` 避免被抽屉裁掉）。
 *
 * 缩略图地址由 `useScreenshotUrls` 以 blob 取回（截图下载带归属鉴权，不能直连 URL）。
 */
import { computed } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import type { FeedbackAttachment } from '@/api/feedback'
import { getFeedbackScreenshotBlob } from '@/api/feedback'
import { useScreenshotUrls } from '../composables/useScreenshotUrls'

const props = defineProps<{ items: FeedbackAttachment[] }>()

const { t } = useI18n()
const isImage = (att: FeedbackAttachment) => (att.contentType || '').startsWith('image/')
const images = computed(() => props.items.filter(isImage))
const docs = computed(() => props.items.filter((i) => !isImage(i)))
const urls = useScreenshotUrls(images)
const list = computed(() => images.value.map((i) => urls.value[i.id] ?? ''))

async function download(att: FeedbackAttachment) {
  try {
    const blob = await getFeedbackScreenshotBlob(att.id)
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = att.name || `attachment-${att.id}`
    a.click()
    URL.revokeObjectURL(url)
  } catch {
    ElMessage.error(t('feedback.detail.downloadFailed'))
  }
}
</script>

<template>
  <div v-if="props.items.length" class="fb-gallery-wrap">
    <div v-if="images.length" class="fb-gallery">
      <el-image
        v-for="(item, index) in images"
        :key="item.id"
        class="fb-gallery-item"
        :src="urls[item.id] || ''"
        :alt="item.name"
        fit="cover"
        preview-teleported
        hide-on-click-modal
        :preview-src-list="list"
        :initial-index="index"
      />
    </div>
    <div v-if="docs.length" class="fb-files">
      <button
        v-for="item in docs"
        :key="item.id"
        type="button"
        class="fb-file"
        :title="item.name"
        @click="download(item)"
      >
        <el-icon><Document /></el-icon>
        <span class="fb-file-name">{{ item.name }}</span>
        <el-icon class="fb-file-download"><Download /></el-icon>
      </button>
    </div>
  </div>
</template>

<style scoped>
.fb-gallery-wrap {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.fb-files {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.fb-file {
  display: inline-flex;
  align-items: center;
  gap: var(--bs-space-2);
  max-width: 260px;
  padding: var(--bs-space-2) var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
  cursor: pointer;
}

.fb-file-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.fb-gallery {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.fb-gallery-item {
  width: 104px;
  height: 104px;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  cursor: zoom-in;
}
.fb-gallery-doc {
  display: flex;
  align-items: center;
  justify-content: center;
  padding: var(--bs-space-2);
  text-align: center;
  text-decoration: none;
  color: var(--bs-color-fg-secondary);
  background: var(--bs-color-fill-light);
  cursor: pointer;
}

.fb-gallery-doc-name {
  max-width: 100%;
  font-size: var(--bs-typography-font-size-xs);
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
