<script setup lang="ts">
/**
 * 版本历史抽屉（上传新版本 / 回滚到历史版本）。
 *
 * 抽屉打开时按 `document` 重新拉版本列表；上传或回滚成功后重新拉版本并 `emit('changed')`
 * 让父组件刷新目录（版本文件大小会变）。
 */
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  listKnowledgeVersions,
  rollbackKnowledgeVersion,
  uploadKnowledgeVersion,
} from '@/api/knowledge'
import type { KnowledgeDocument, KnowledgeVersion } from '@/api/types'

defineOptions({ name: 'DocumentVersionDrawer' })

const props = defineProps<{
  visible: boolean
  document: KnowledgeDocument | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'changed'): void
}>()

const { t } = useI18n()

const versions = ref<KnowledgeVersion[]>([])
const versionComment = ref('')
const versionFile = ref<File | null>(null)

async function loadVersions() {
  if (!props.document) return
  try {
    const data = await listKnowledgeVersions(props.document.id)
    versions.value = data.items ?? []
  } catch {
    versions.value = []
  }
}

// 与原 `openVersions` 等价：置目标 + 打开 + 清空上传表单 + 拉版本列表
watch(
  () => [props.visible, props.document] as const,
  ([visible]) => {
    if (!visible) return
    versionComment.value = ''
    versionFile.value = null
    void loadVersions()
  },
)

function onVersionChange(file: { raw?: File }) {
  versionFile.value = file.raw ?? null
}

async function submitVersion() {
  if (!props.document || !versionFile.value) return
  const fd = new FormData()
  fd.append('file', versionFile.value)
  fd.append('comment', versionComment.value)
  await uploadKnowledgeVersion(props.document.id, fd)
  ElMessage.success(t('common.message.saveSuccess'))
  versionComment.value = ''
  versionFile.value = null
  await loadVersions()
  emit('changed')
}

async function doRollback(ver: KnowledgeVersion) {
  if (!props.document) return
  await rollbackKnowledgeVersion(props.document.id, ver.id)
  ElMessage.success(t('knowledge.doc.rollbackDone', { v: ver.versionNo }))
  await loadVersions()
  emit('changed')
}
</script>

<template>
  <el-drawer
    :model-value="props.visible"
    :title="t('knowledge.doc.versions')"
    size="var(--bs-layout-drawer-md)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <div class="version-upload">
      <el-upload
        :auto-upload="false"
        :show-file-list="true"
        :limit="1"
        :on-change="onVersionChange"
      >
        <el-button>{{ t('knowledge.doc.newVersion') }}</el-button>
      </el-upload>
      <el-input
        v-model="versionComment"
        :placeholder="t('knowledge.doc.versionComment')"
        style="margin-top: 8px"
      />
      <el-button type="primary" style="margin-top: 8px" @click="submitVersion()">
        {{ t('common.action.submit') }}
      </el-button>
    </div>
    <el-table :data="versions" size="small" style="margin-top: 12px">
      <el-table-column prop="versionNo" :label="t('knowledge.doc.version')" width="80" />
      <el-table-column prop="fileName" :label="t('knowledge.common.name')" min-width="180" />
      <el-table-column prop="operatorName" :label="t('knowledge.common.operator')" width="110" />
      <el-table-column prop="createTime" :label="t('knowledge.common.createTime')" min-width="150" />
      <el-table-column :label="t('common.action.operate')" width="120" align="center">
        <template #default="{ row }">
          <el-button link type="primary" @click="doRollback(row as KnowledgeVersion)">
            {{ t('knowledge.doc.rollback') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-drawer>
</template>

<style scoped>
.version-upload {
  padding-bottom: var(--bs-space-2);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}
</style>
