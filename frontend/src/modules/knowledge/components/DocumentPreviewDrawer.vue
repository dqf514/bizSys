<script setup lang="ts">
/**
 * 在线浏览抽屉（0.52.0 起按格式给对应查看器）。
 *
 * - `image` / `pdf`：父组件用 blob 取回后传 `fileUrl`（**不能 `<img src>` / `<iframe src>` 直连**，
 *   那样不带 Authorization 头）；
 * - `html`：Word / Excel / PPT / CSV 的**带版式片段**（服务端已 `html.escape`，只含语义标签）；
 * - `text`：纯文本类。
 */
import { useI18n } from 'vue-i18n'
import type { KnowledgePreview } from '@/api/types'

defineOptions({ name: 'DocumentPreviewDrawer' })

const props = defineProps<{
  visible: boolean
  title: string
  data: KnowledgePreview | null
  fileUrl: string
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
      <img :src="props.fileUrl" :alt="props.title" />
    </div>
    <iframe v-else-if="props.data?.kind === 'pdf'" class="preview-pdf" :src="props.fileUrl" :title="props.title" />
    <!-- 服务端已对全部文本做 html.escape，片段只含 h1-h6/p/ul/li/table/strong/em/br -->
    <!-- eslint-disable-next-line vue/no-v-html -->
    <div v-else-if="props.data?.kind === 'html'" class="preview-html" v-html="props.data.html || ''" />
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

.preview-pdf {
  width: 100%;
  height: calc(100vh - 160px);
  border: none;
}

.preview-text {
  white-space: pre-wrap;
  word-break: break-word;
  font-family: inherit;
  line-height: 1.7;
  margin: 0;
}

.preview-html {
  line-height: 1.7;
  word-break: break-word;
}

.preview-html :deep(h1),
.preview-html :deep(h2),
.preview-html :deep(h3),
.preview-html :deep(h4) {
  margin: var(--bs-space-4) 0 var(--bs-space-2);
  font-weight: 600;
}

.preview-html :deep(p) {
  margin: 0 0 var(--bs-space-2);
}

.preview-html :deep(ul) {
  margin: 0 0 var(--bs-space-2);
  padding-left: var(--bs-space-5);
}

.preview-html :deep(table) {
  width: 100%;
  margin-bottom: var(--bs-space-3);
  border-collapse: collapse;
  font-size: var(--bs-typography-font-size-sm);
}

.preview-html :deep(th),
.preview-html :deep(td) {
  padding: 6px var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  text-align: left;
  vertical-align: top;
}

.preview-html :deep(th) {
  background: var(--bs-color-fill-light);
  font-weight: 600;
}

.preview-html :deep(pre) {
  white-space: pre-wrap;
  margin: 0;
}
</style>
