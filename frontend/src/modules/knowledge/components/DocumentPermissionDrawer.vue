<script setup lang="ts">
/**
 * 权限与分享抽屉（文档级授权）。
 *
 * 抽屉打开时按 `document` 重置授权表单并拉取当前授权列表；增删都走
 * `setKnowledgePermissions`（整体覆盖式提交），所以每次都要带上全量列表。
 */
import { reactive, ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import {
  getKnowledgePermissionOptions,
  listKnowledgePermissions,
  setKnowledgePermissions,
} from '@/api/knowledge'
import type { KnowledgeDocument, KnowledgePermission } from '@/api/types'

defineOptions({ name: 'DocumentPermissionDrawer' })

const props = defineProps<{
  visible: boolean
  document: KnowledgeDocument | null
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
}>()

const { t } = useI18n()

const permissions = ref<KnowledgePermission[]>([])
const permForm = reactive({
  subjectType: 'user',
  subjectId: null as number | null,
  subjectName: '',
  perm: 'read',
  isExternal: 0,
})

/** 授权对象候选：按当前类型（人员 / 角色 / 部门）远程查 */
function fetchSubjects(q: string): Promise<RemoteOption[]> {
  return getKnowledgePermissionOptions(permForm.subjectType as 'user' | 'role' | 'dept', q)
}

/** 选中后同时回填 id 与名称（名称用于列表展示，后端也存一份快照） */
function onSubjectChange(value: number | string | null, option?: RemoteOption) {
  permForm.subjectId = value === null ? null : Number(value)
  permForm.subjectName = option?.label ?? ''
}

/** 切换类型时清空已选对象（人员 id 与角色 id 不是一回事） */
function onSubjectTypeChange() {
  permForm.subjectId = null
  permForm.subjectName = ''
}

function resetPermForm() {
  permForm.subjectType = 'user'
  permForm.subjectId = null
  permForm.subjectName = ''
  permForm.perm = 'read'
  permForm.isExternal = 0
}

async function loadPermissions() {
  if (!props.document) return
  try {
    const data = await listKnowledgePermissions(props.document.id)
    permissions.value = data.items ?? []
  } catch {
    permissions.value = []
  }
}

// 与原 `openPermissions` 等价：置目标 + 打开 + 重置表单 + 拉授权列表
watch(
  () => [props.visible, props.document] as const,
  ([visible]) => {
    if (!visible) return
    resetPermForm()
    void loadPermissions()
  },
)

async function addPermission() {
  if (!props.document || !permForm.subjectId) {
    ElMessage.warning(t('knowledge.perm.add'))
    return
  }
  const next = [
    ...permissions.value.map((p) => ({
      subjectType: p.subjectType,
      subjectId: p.subjectId,
      subjectName: p.subjectName,
      perm: p.perm,
      isExternal: p.isExternal,
      expireAt: p.expireAt ? p.expireAt : null,
    })),
    {
      subjectType: permForm.subjectType,
      subjectId: permForm.subjectId,
      subjectName: permForm.subjectName,
      perm: permForm.perm,
      isExternal: permForm.isExternal,
      expireAt: null,
    },
  ]
  const res = await setKnowledgePermissions(props.document.id, next as never)
  permissions.value = res.items ?? []
  resetPermForm()
  ElMessage.success(t('knowledge.perm.saved'))
}

async function removePermission(p: KnowledgePermission) {
  if (!props.document) return
  await setKnowledgePermissions(
    props.document.id,
    permissions.value
      .filter((x) => x.id !== p.id)
      .map((x) => ({
        subjectType: x.subjectType,
        subjectId: x.subjectId,
        subjectName: x.subjectName,
        perm: x.perm,
        isExternal: x.isExternal,
        expireAt: x.expireAt ? x.expireAt : null,
      })) as never,
  )
  await loadPermissions()
}
</script>

<template>
  <el-drawer
    :model-value="props.visible"
    :title="t('knowledge.perm.title')"
    size="var(--bs-layout-drawer-md)"
    append-to-body
    @update:model-value="emit('update:visible', $event)"
  >
    <el-alert :title="t('knowledge.perm.hint')" type="info" :closable="false" show-icon />
    <el-form label-position="top" style="margin-top: 12px">
      <el-form-item :label="t('knowledge.perm.subjectType')">
        <el-radio-group v-model="permForm.subjectType" @change="onSubjectTypeChange">
          <el-radio value="user">{{ t('knowledge.perm.subjectUser') }}</el-radio>
          <el-radio value="role">{{ t('knowledge.perm.subjectRole') }}</el-radio>
          <el-radio value="dept">{{ t('knowledge.perm.subjectDept') }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t('knowledge.perm.subject')">
        <RemoteSelect
          :key="permForm.subjectType"
          :model-value="permForm.subjectId"
          :fetch="fetchSubjects"
          :placeholder="t('knowledge.perm.subjectPlaceholder')"
          @change="onSubjectChange"
        />
      </el-form-item>
      <el-form-item :label="t('knowledge.perm.perm')">
        <el-select v-model="permForm.perm" style="width: 160px">
          <el-option :label="t('knowledge.perm.permRead')" value="read" />
          <el-option :label="t('knowledge.perm.permEdit')" value="edit" />
          <el-option :label="t('knowledge.perm.permManage')" value="manage" />
        </el-select>
        <el-checkbox
          v-model="permForm.isExternal"
          :true-value="1"
          :false-value="0"
          style="margin-left: 16px"
        >
          {{ t('knowledge.perm.external') }}
        </el-checkbox>
      </el-form-item>
      <el-button type="primary" @click="addPermission()">{{ t('knowledge.perm.add') }}</el-button>
    </el-form>

    <el-table :data="permissions" size="small" style="margin-top: 12px">
      <el-table-column prop="subjectName" :label="t('knowledge.perm.subject')" min-width="140" />
      <el-table-column prop="subjectType" :label="t('knowledge.perm.subjectType')" width="110" />
      <el-table-column prop="perm" :label="t('knowledge.perm.perm')" width="100" />
      <el-table-column :label="t('knowledge.perm.internal')" width="90" align="center">
        <template #default="{ row }">
          <el-tag size="small" :type="row.isExternal ? 'warning' : 'info'">
            {{ row.isExternal ? t('knowledge.perm.external') : t('knowledge.perm.internal') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="t('common.action.operate')" width="90" align="center">
        <template #default="{ row }">
          <el-button link type="danger" @click="removePermission(row as KnowledgePermission)">
            {{ t('common.action.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-drawer>
</template>
