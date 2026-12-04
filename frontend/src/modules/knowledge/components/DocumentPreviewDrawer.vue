<script setup lang="ts">
/**
 * 在线浏览抽屉。
 *
 * 纯视图：服务端抽文本（`previewKnowledgeDocument`）与图片 blob 的加载留在父组件，
 * 这里只负责按 `kind` 分支渲染。
 */
import { useI18n } from 'vue-i18n'
import type { KnowledgePreview } from '@/api/types'

defineOptions({ name: 'DocumentPreviewDrawer' })

const props = defineProps<{
  visible: boolean
  title: string
  data: KnowledgePreview | null
  imageUrl: string
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'closed'): void
}>()

const { t } = useI18n()
</script>

<template>
  <el-drawer
    :model-value="props.visible"
    :title="props.title || t('knowledge.doc.preview')"
    size="var(--bs-layout-drawer-lg)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
    @closed="emit('closed')"
  >
    <div v-if="props.data?.kind === 'image'" class="preview-image">
      <img :src="props.imageUrl" :alt="props.title" />
    </div>
    <pre v-else-if="props.data?.kind === 'text'" class="preview-text">{{ props.data.text }}</pre>
    <el-empty v-else :description="props.data?.message || t('knowledge.doc.noPreview')" />
  </el-drawer>
</template>

<style scoped>
.preview-image {
  text-align: center;
}

.preview-image img {
  max-width: 100%;
}

.preview-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  line-height: 1.7;
  margin: 0;
}
</style>
