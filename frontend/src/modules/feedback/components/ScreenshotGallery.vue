<script setup lang="ts">
/**
 * 反馈截图墙：缩略图 + 点击放大（`el-image` 自带灯箱，`preview-teleported` 避免被抽屉裁掉）。
 *
 * 缩略图地址由 `useScreenshotUrls` 以 blob 取回（截图下载带归属鉴权，不能直连 URL）。
 */
import { computed, toRef } from 'vue'
import type { FeedbackAttachment } from '@/api/feedback'
import { useScreenshotUrls } from '../composables/useScreenshotUrls'

const props = defineProps<{ items: FeedbackAttachment[] }>()

const urls = useScreenshotUrls(toRef(props, 'items'))
const list = computed(() => props.items.map((i) => urls.value[i.id] ?? ''))
</script>

<template>
  <div v-if="props.items.length" class="fb-gallery">
    <el-image
      v-for="(item, index) in props.items"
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
</template>

<style scoped>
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
</style>
