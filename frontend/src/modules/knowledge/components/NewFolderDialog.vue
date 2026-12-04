<script setup lang="ts">
/**
 * 新建文件夹弹窗。
 *
 * 纯视图：表单状态与 `createKnowledgeFolder` 调用留在父组件（它还要复用当前的
 * 空间 / 文件夹 / 分类上下文）。
 */
import { useI18n } from 'vue-i18n'
import type { KnowledgeFolder } from '@/api/types'
import type { DriveOption } from '@/modules/knowledge/types'

defineOptions({ name: 'NewFolderDialog' })

const props = defineProps<{
  visible: boolean
  name: string
  parentId: number | null
  categoryId: number | null
  folderTree: KnowledgeFolder[]
  categoryOptions: DriveOption[]
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'update:name', v: string): void
  (e: 'update:parentId', v: number | null): void
  (e: 'update:categoryId', v: number | null): void
  (e: 'submit'): void
}>()

const { t } = useI18n()
</script>

<template>
  <el-dialog
    :model-value="props.visible"
    :title="t('knowledge.common.newFolder')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <el-form label-position="top">
      <el-form-item :label="t('knowledge.common.name')">
        <el-input :model-value="props.name" @update:model-value="emit('update:name', $event)" />
      </el-form-item>
      <el-form-item :label="t('knowledge.common.parentFolder')">
        <el-tree-select
          :model-value="props.parentId"
          :data="props.folderTree"
          node-key="id"
          :props="{ label: 'name', children: 'children' }"
          check-strictly
          clearable
          style="width: 100%"
          @update:model-value="emit('update:parentId', $event)"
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
    </el-form>
    <template #footer>
      <div class="dialog-footer">
        <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="emit('submit')">{{ t('common.action.save') }}</el-button>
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
