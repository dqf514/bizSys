<script setup lang="ts">
/**
 * 文档权限抽屉（统一 ACL 的文档级入口）：
 * 支持允许 / 拒绝、快捷档位 + 细粒度能力勾选、有效期；与「文件管理 → 权限管理」共用同一张权限表。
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
import type { KnowledgePermission } from '@/api/types'

defineOptions({ name: 'DocumentPermissionDrawer' })

const props = defineProps<{
  visible: boolean
  document: KnowledgeDocumentLike | null
}>()

interface KnowledgeDocumentLike {
  id: number
  title: string
}

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
}>()

const { t } = useI18n()

const CAP_LIST = ['browse', 'preview', 'download', 'upload', 'edit', 'delete', 'share', 'manage']
type PresetKey = 'read' | 'edit' | 'manage'
const PRESETS: Record<PresetKey, string[]> = {
  read: ['browse', 'preview', 'download'],
  edit: ['browse', 'preview', 'download', 'upload', 'edit'],
  manage: [...CAP_LIST],
}

const permissions = ref<KnowledgePermission[]>([])
const permForm = reactive({
  subjectType: 'user' as 'user' | 'role' | 'dept',
  subjectId: null as number | null,
  subjectName: '',
  effect: 'allow' as 'allow' | 'deny',
  perm: 'read',
  actions: [...PRESETS.read] as string[],
  isExternal: 0,
  expireAt: '',
})

function fetchSubjects(q: string): Promise<RemoteOption[]> {
  return getKnowledgePermissionOptions(permForm.subjectType, q).then((rows) =>
    (rows ?? []).map((x) => ({ id: x.id, label: x.label })),
  )
}

function onSubjectChange(value: number | string | null, option?: RemoteOption) {
  permForm.subjectId = value === null ? null : Number(value)
  permForm.subjectName = option?.label ?? ''
}

function onSubjectTypeChange() {
  permForm.subjectId = null
  permForm.subjectName = ''
}

function onPresetChange(p: string) {
  permForm.actions = [...(PRESETS[p as PresetKey] ?? PRESETS.read)]
}

function resetPermForm() {
  permForm.subjectType = 'user'
  permForm.subjectId = null
  permForm.subjectName = ''
  permForm.effect = 'allow'
  permForm.perm = 'read'
  permForm.actions = [...PRESETS.read]
  permForm.isExternal = 0
  permForm.expireAt = ''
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

watch(
  () => [props.visible, props.document] as const,
  ([visible]) => {
    if (!visible) return
    resetPermForm()
    void loadPermissions()
  },
)

function toPayload(list: KnowledgePermission[]): Partial<KnowledgePermission>[] {
  return list.map((p) => ({
    subjectType: p.subjectType,
    subjectId: p.subjectId,
    subjectName: p.subjectName,
    perm: p.perm,
    effect: p.effect || 'allow',
    actions: p.actions || [],
    propagate: 1,
    isExternal: p.isExternal,
    expireAt: p.expireAt || undefined,
  }))
}

async function addPermission() {
  if (!props.document || !permForm.subjectId) {
    ElMessage.warning(t('knowledge.perm.add'))
    return
  }
  const next: Partial<KnowledgePermission>[] = [
    ...toPayload(permissions.value),
    {
      subjectType: permForm.subjectType,
      subjectId: permForm.subjectId,
      subjectName: permForm.subjectName,
      perm: permForm.perm,
      effect: permForm.effect,
      actions: [...permForm.actions],
      propagate: 1,
      isExternal: 0, // 内部权限由 ACL 规则表统一表达；外部走分享链接
      expireAt: permForm.expireAt || undefined,
    },
  ]
  try {
    const res = await setKnowledgePermissions(props.document.id, next)
    permissions.value = res.items ?? []
    resetPermForm()
    ElMessage.success(t('knowledge.perm.saved'))
  } catch {
    /* http 层已提示（含企业自助授权策略拦截） */
  }
}

async function removePermission(p: KnowledgePermission) {
  if (!props.document) return
  const res = await setKnowledgePermissions(
    props.document.id,
    toPayload(permissions.value.filter((x) => x.id !== p.id)),
  )
  permissions.value = res.items ?? []
  await loadPermissions()
}

function permLabel(perm: string) {
  if (perm === 'manage') return t('knowledge.perm.permManage')
  if (perm === 'edit') return t('knowledge.perm.permEdit')
  return t('knowledge.perm.permRead')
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
    <el-form label-position="top" class="perm-form">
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
      <el-form-item :label="t('knowledge.perm.effect')">
        <el-radio-group v-model="permForm.effect">
          <el-radio value="allow">{{ t('knowledge.perm.allow') }}</el-radio>
          <el-radio value="deny">{{ t('knowledge.perm.deny') }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t('knowledge.perm.perm')">
        <el-select v-model="permForm.perm" style="width: 180px" @change="onPresetChange">
          <el-option :label="t('knowledge.perm.permRead')" value="read" />
          <el-option :label="t('knowledge.perm.permEdit')" value="edit" />
          <el-option :label="t('knowledge.perm.permManage')" value="manage" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.perm.actions')">
        <el-checkbox-group v-model="permForm.actions" class="caps-grid">
          <el-checkbox v-for="c in CAP_LIST" :key="c" :value="c">{{ t(`knowledge.caps.${c}`) }}</el-checkbox>
        </el-checkbox-group>
      </el-form-item>
      <el-form-item :label="t('knowledge.perm.expireAt')">
        <el-date-picker v-model="permForm.expireAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" clearable style="width: 100%" />
      </el-form-item>
      <el-button type="primary" @click="addPermission">{{ t('knowledge.perm.add') }}</el-button>
    </el-form>

    <el-table :data="permissions" size="small" class="perm-table">
      <el-table-column prop="subjectName" :label="t('knowledge.perm.subject')" min-width="110" />
      <el-table-column :label="t('knowledge.perm.effect')" width="85">
        <template #default="{ row }">
          <el-tag size="small" :type="row.effect === 'deny' ? 'danger' : 'success'">
            {{ row.effect === 'deny' ? t('knowledge.perm.deny') : t('knowledge.perm.allow') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="t('knowledge.perm.actions')" min-width="200">
        <template #default="{ row }">
          <div class="perm-tags">
            <el-tag v-for="a in (row.actions || []).slice(0, 4)" :key="a" size="small" effect="plain">
              {{ t(`knowledge.caps.${a}`) }}
            </el-tag>
            <span v-if="!(row.actions || []).length">{{ permLabel(row.perm) }}</span>
          </div>
          <div v-if="row.expireAt" class="perm-exp">{{ row.expireAt }}</div>
        </template>
      </el-table-column>
      <el-table-column :label="t('common.action.operate')" width="80" align="center">
        <template #default="{ row }">
          <el-button link type="danger" @click="removePermission(row as KnowledgePermission)">
            {{ t('common.action.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-drawer>
</template>

<style scoped>
.perm-form {
  margin-top: var(--bs-space-3);
}

.caps-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  width: 100%;
}

.perm-table {
  margin-top: var(--bs-space-3);
}

.perm-tags {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.perm-exp {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
