<script setup lang="ts">
/**
 * 文档上传弹窗（单个 / 批量）。
 *
 * 纯视图：表单状态与提交逻辑都在 `useDocumentUpload` 里，父组件用 v-model 下发。
 */
import { useI18n } from 'vue-i18n'
import type { KnowledgeFolder } from '@/api/types'
import type { DriveOption } from '@/modules/knowledge/types'

defineOptions({ name: 'UploadDialog' })

const props = defineProps<{
  visible: boolean
  mode: 'single' | 'batch'
  uploading: boolean
  docTitle: string
  spaceId: number | null
  folderId: number | null
  categoryId: number | null
  spaceOptions: DriveOption[]
  folderTree: KnowledgeFolder[]
  categoryOptions: DriveOption[]
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'update:docTitle', v: string): void
  (e: 'update:spaceId', v: number | null): void
  (e: 'update:folderId', v: number | null): void
  (e: 'update:categoryId', v: number | null): void
  (e: 'singleChange', file: { raw?: File }): void
  (e: 'batchChange', file: { raw?: File }): void
  (e: 'submit'): void
}>()

const { t } = useI18n()

function onSinglePick(file: { raw?: File }) {
  emit('singleChange', file)
}

function onBatchPick(file: { raw?: File }) {
  emit('batchChange', file)
}
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('knowledge.doc.upload')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item v-if="props.mode === 'single'" :label="t('knowledge.doc.docTitle')">
        <el-input
          :model-value="props.docTitle"
          @update:model-value="emit('update:docTitle', $event)"
        />
      </el-form-item>
      <el-form-item :label="t('knowledge.common.space')">
        <el-select
          :model-value="props.spaceId"
          style="width: 100%"
          @update:model-value="emit('update:spaceId', $event)"
        >
          <el-option
            v-for="o in props.spaceOptions"
            :key="o.value"
            :label="o.label"
            :value="o.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.common.folder')">
        <el-tree-select
          :model-value="props.folderId"
          :data="props.folderTree"
          node-key="id"
          :props="{ label: 'name', children: 'children' }"
          check-strictly
          clearable
          style="width: 100%"
          @update:model-value="emit('update:folderId', $event)"
        />
      </el-form-item>
      <el-form-item :label="t('knowledge.common.category')">
        <el-select
          :model-value="props.categoryId"
          clearable
          style="width: 100%"
          @update:model-value="emit('update:categoryId', $event)"
        >
          <el-option
            v-for="c in props.categoryOptions"
            :key="c.value"
            :label="c.label"
            :value="c.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.doc.upload')">
        <el-upload
          v-if="props.mode === 'single'"
          :auto-upload="false"
          :show-file-list="true"
          :limit="1"
          :on-change="onSinglePick"
        >
          <el-button>{{ t('common.action.upload') }}</el-button>
        </el-upload>
        <el-upload
          v-else
          :auto-upload="false"
          :show-file-list="true"
          multiple
          :on-change="onBatchPick"
        >
          <el-button>{{ t('common.action.upload') }}</el-button>
        </el-upload>
      </el-form-item>
    </el-form>
    <template #footer>
      <div class="dialog-footer">
        <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="props.uploading" @click="emit('submit')">
          {{ t('common.action.submit') }}
        </el-button>
      </div>
    </template>
  </el-dialog>
</template>

<style scoped>
.dialog-footer {
  display: flex;
  justify-content: flex-end;
  gap: var(--bs-space-2);
}
</style>
