<script setup lang="ts">
/**
 * 权限管理（企业文件权限中枢页面）：统一管理知识库、业务附件与未来 NAS 路径的 ACL 规则，
 * 并提供「有效权限溯源」与「按主体反查规则」两个企业级审计工具。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import UserSelect from '@/components/form/UserSelect.vue'
import AclRuleDrawer from '@/modules/knowledge/components/AclRuleDrawer.vue'
import {
  getAclBySubject,
  getAclCounts,
  getAclEffective,
  getKnowledgePermissionOptions,
  listAclRules,
  lookupAclTargets,
} from '@/api/knowledge'
import { useListPage } from '@/composables/useListPage'
import type { AclEffectiveResult, FileHubResourceType, KnowledgePermission } from '@/api/types'

defineOptions({ name: 'AclCenter' })

const { t } = useI18n()

const CAP_LIST = ['browse', 'preview', 'download', 'upload', 'edit', 'delete', 'share', 'manage']

const searchModel = ref<Record<string, unknown>>({ q: '' })

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'knowledge.acl.all', count: 0 },
  { value: 'allow', labelKey: 'knowledge.acl.allow', count: 0 },
  { value: 'deny', labelKey: 'knowledge.acl.deny', count: 0 },
])

const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'knowledge.acl.searchName', width: 240 },
  {
    key: 'resourceType',
    labelKey: 'knowledge.acl.resourceType',
    type: 'select',
    width: 180,
    options: [
      { value: 'space', label: t('knowledge.acl.typeSpace') },
      { value: 'folder', label: t('knowledge.acl.typeFolder') },
      { value: 'document', label: t('knowledge.acl.typeDocument') },
      { value: 'attachment', label: t('knowledge.acl.typeAttachment') },
      { value: 'path', label: t('knowledge.acl.typePath') },
    ],
  },
])

const list = useListPage<KnowledgePermission>({
  fetch: async (params) => {
    const data = await listAclRules({
      ...params,
      q: String(searchModel.value.q ?? '') || undefined,
      resourceType: (String(searchModel.value.resourceType ?? '') || undefined) as string | undefined,
      effect: params.status && params.status !== 'all' ? String(params.status) : undefined,
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

async function loadCounts() {
  try {
    const c = await getAclCounts({
      resourceType: String(searchModel.value.resourceType ?? '') || undefined,
    })
    for (const tab of statusTabs.value) tab.count = c[tab.value] ?? 0
  } catch {
    /* counts 可选 */
  }
}

const typeLabelMap = computed<Record<string, string>>(() => ({
  space: t('knowledge.acl.typeSpace'),
  folder: t('knowledge.acl.typeFolder'),
  document: t('knowledge.acl.typeDocument'),
  attachment: t('knowledge.acl.typeAttachment'),
  path: t('knowledge.acl.typePath'),
}))

const columns: ListColumn[] = [
  { prop: 'targetLabel', labelKey: 'knowledge.acl.target', minWidth: 220, slot: 'targetLabel' },
  { prop: 'resourceType', labelKey: 'knowledge.acl.resourceType', width: 115, slot: 'resourceType' },
  { prop: 'subjectName', labelKey: 'knowledge.acl.subject', width: 170, slot: 'subject' },
  { prop: 'effect', labelKey: 'knowledge.acl.effectLabel', width: 110, slot: 'effect' },
  { prop: 'actions', labelKey: 'knowledge.acl.actionsCol', minWidth: 220, slot: 'actions' },
  { prop: 'propagate', labelKey: 'knowledge.acl.propagate', width: 115, slot: 'propagate' },
  { prop: 'expireAt', labelKey: 'knowledge.acl.expireAt', width: 165, slot: 'expireAt' },
  { prop: 'ops', labelKey: 'common.action.operate', width: 100, fixed: 'right', slot: 'ops' },
]

/* ---------------- 新建 / 编辑抽屉 ---------------- */

const drawerVisible = ref(false)
const editingRule = ref<KnowledgePermission | null>(null)

function openCreate() {
  editingRule.value = null
  drawerVisible.value = true
}

function openEdit(row: KnowledgePermission) {
  editingRule.value = row
  drawerVisible.value = true
}

function rowActions(): ActionItem[] {
  return [{ key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'knowledge:acl:edit' }]
}

/* ---------------- 权限溯源抽屉 ---------------- */

const CAP_LABELS = computed<Record<string, string>>(() =>
  Object.fromEntries(CAP_LIST.map((c) => [c, t(`knowledge.caps.${c}`)])),
)

const insVisible = ref(false)
const insLoading = ref(false)
const insResult = ref<AclEffectiveResult | null>(null)
const insTargets = ref<{ key: string; label: string }[]>([])
const insForm = reactive({
  resourceType: 'document' as FileHubResourceType,
  targetKey: '',
  resourceId: 0,
  resourceKey: '',
  userId: null as number | null,
})

async function searchInsTargets(q: string) {
  if (insForm.resourceType === 'path') return
  try {
    const res = await lookupAclTargets(
      insForm.resourceType as 'space' | 'folder' | 'document' | 'attachment',
      q || undefined,
    )
    insTargets.value = (res.items ?? []).map((x) => ({
      key: `${x.id}::${x.resourceKey || ''}`,
      label: `${x.label}${x.sub ? ` (${x.sub})` : ''}`,
    }))
  } catch {
    insTargets.value = []
  }
}

function onInsTargetChange(k: string | number | null) {
  const [idPart, rkey = ''] = String(k ?? '').split('::')
  insForm.resourceId = Number(idPart) || 0
  insForm.resourceKey = rkey
}

async function runInspect() {
  if (!insForm.userId) {
    ElMessage.warning(t('knowledge.acl.selectUser'))
    return
  }
  insLoading.value = true
  try {
    insResult.value = await getAclEffective({
      resourceType: insForm.resourceType,
      resourceId: insForm.resourceType === 'path' ? 0 : insForm.resourceId,
      resourceKey: insForm.resourceType === 'path' ? insForm.resourceKey : insForm.resourceKey,
      userId: insForm.userId,
    })
  } catch {
    /* http 已提示 */
  } finally {
    insLoading.value = false
  }
}

const traceRows = computed(() => {
  if (!insResult.value) return []
  return CAP_LIST.map((c) => ({ cap: c, label: CAP_LABELS.value[c], ...(insResult.value?.trace?.[c] || { allowed: false, sourceLabel: '' }) }))
})

/* ---------------- 按主体查规则抽屉 ---------------- */

const subjVisible = ref(false)
const subjLoading = ref(false)
const subjRows = ref<KnowledgePermission[]>([])
const subjForm = reactive({
  subjectType: 'user' as 'user' | 'role' | 'dept',
  subjectId: null as number | null,
})

async function fetchSubjects(q: string): Promise<RemoteOption[]> {
  const rows = await getKnowledgePermissionOptions(subjForm.subjectType, q || undefined)
  return (rows ?? []).map((x: Record<string, unknown>) => ({
    id: Number(x.id),
    label: String(x.label ?? x.name ?? x.id),
  }))
}

async function runBySubject() {
  if (!subjForm.subjectId) {
    ElMessage.warning(t('knowledge.acl.selectSubject'))
    return
  }
  subjLoading.value = true
  try {
    const res = await getAclBySubject({
      subjectType: subjForm.subjectType,
      subjectId: subjForm.subjectId,
      page: 1,
      size: 200,
    })
    subjRows.value = res.items ?? []
  } catch {
    subjRows.value = []
  } finally {
    subjLoading.value = false
  }
}

function editFromSubject(row: KnowledgePermission) {
  subjVisible.value = false
  openEdit(row)
}

onMounted(() => {
  void loadCounts()
})
</script>

<template>
  <ListPage :title="t('knowledge.acl.title')" :loading="list.loading.value">
    <template #actions>
      <el-button @click="subjVisible = true; subjRows = []">{{ t('knowledge.acl.bySubject') }}</el-button>
      <el-button @click="insVisible = true; insResult = null; insForm.resourceType === 'path' || searchInsTargets('')">
        {{ t('knowledge.acl.inspector') }}
      </el-button>
      <el-button v-permission="'knowledge:acl:edit'" type="primary" @click="openCreate">
        {{ t('knowledge.acl.newRule') }}
      </el-button>
    </template>

    <template #searchBar>
      <div class="acl-search-wrap">
        <SearchBar
          v-model="searchModel"
          :fields="searchFields"
          @search="list.search()"
          @reset="searchModel = { q: '', resourceType: '' }; list.reset()"
        />
      </div>
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status || 'all')"
        @update:model-value="list.setStatus($event)"
      />
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="list.items.value"
        :loading="list.loading.value"
        :total="list.total.value"
        :page="Number(list.query.page)"
        :size="Number(list.query.size)"
        @update:page="list.setPage"
        @update:size="list.setSize"
      >
        <template #targetLabel="{ row }">
          <el-button link type="primary" @click="openEdit(row)">{{ row.targetLabel || `${row.resourceType}#${row.resourceId}` }}</el-button>
        </template>
        <template #resourceType="{ row }">
          <el-tag size="small" effect="plain">{{ typeLabelMap[row.resourceType] || row.resourceType }}</el-tag>
        </template>
        <template #subject="{ row }">
          {{ t(`knowledge.acl.${row.subjectType}`) }} · {{ row.subjectName || row.subjectId }}
        </template>
        <template #effect="{ row }">
          <el-tag size="small" :type="row.effect === 'deny' ? 'danger' : 'success'">
            {{ row.effect === 'deny' ? t('knowledge.acl.deny') : t('knowledge.acl.allow') }}
          </el-tag>
          <el-tag v-if="row.expired" size="small" type="info" class="inline-tag">{{ t('knowledge.acl.expired') }}</el-tag>
        </template>
        <template #actions="{ row }">
          <el-tag v-for="c in (row.actions || []).slice(0, 4)" :key="c" size="small" effect="plain" class="inline-tag">
            {{ CAP_LABELS[c] || c }}
          </el-tag>
          <el-tooltip v-if="(row.actions || []).length > 4" :content="(row.actions || []).map((c: string) => CAP_LABELS[c] || c).join(' / ')">
            <span class="more-caps">+{{ (row.actions || []).length - 4 }}</span>
          </el-tooltip>
        </template>
        <template #propagate="{ row }">
          <span v-if="row.resourceType === 'document' || row.resourceType === 'attachment'">-</span>
          <span v-else>{{ row.propagate === 0 ? t('knowledge.acl.inheritNo') : t('knowledge.acl.inheritYes') }}</span>
        </template>
        <template #expireAt="{ row }">{{ row.expireAt || t('knowledge.acl.neverExpire') }}</template>
        <template #ops="{ row }">
          <ActionBar :actions="rowActions()" @select="() => openEdit(row)" />
        </template>
      </ListTable>
    </template>
  </ListPage>

  <AclRuleDrawer v-model:visible="drawerVisible" :rule="editingRule" @saved="list.refresh()" />

  <!-- 权限溯源 -->
  <el-drawer v-model="insVisible" :title="t('knowledge.acl.inspectorTitle')" size="var(--bs-layout-drawer-md)">
    <el-form label-position="top">
      <el-form-item :label="t('knowledge.acl.resourceType')">
        <el-select v-model="insForm.resourceType" style="width: 100%" @change="insForm.targetKey = ''; insForm.resourceId = 0; insForm.resourceKey = ''; searchInsTargets('')">
          <el-option :label="t('knowledge.acl.typeSpace')" value="space" />
          <el-option :label="t('knowledge.acl.typeFolder')" value="folder" />
          <el-option :label="t('knowledge.acl.typeDocument')" value="document" />
          <el-option :label="t('knowledge.acl.typeAttachment')" value="attachment" />
          <el-option :label="t('knowledge.acl.typePath')" value="path" />
        </el-select>
      </el-form-item>
      <el-form-item v-if="insForm.resourceType !== 'path'" :label="t('knowledge.acl.target')">
        <el-select
          v-model="insForm.targetKey"
          filterable
          remote
          clearable
          :remote-method="searchInsTargets"
          :placeholder="t('knowledge.acl.selectTarget')"
          style="width: 100%"
          @visible-change="(v: boolean) => v && searchInsTargets('')"
          @change="onInsTargetChange"
        >
          <el-option v-for="opt in insTargets" :key="opt.key" :label="opt.label" :value="opt.key" />
        </el-select>
      </el-form-item>
      <el-form-item v-else :label="t('knowledge.acl.targetPath')">
        <el-input v-model="insForm.resourceKey" :placeholder="t('knowledge.acl.targetPathPlaceholder')" />
      </el-form-item>
      <el-form-item :label="t('knowledge.acl.userLabel')">
        <UserSelect v-model="insForm.userId" />
      </el-form-item>
      <el-button type="primary" :loading="insLoading" style="width: 100%" @click="runInspect">
        {{ t('knowledge.acl.runInspect') }}
      </el-button>
    </el-form>

    <template v-if="insResult">
      <el-descriptions :column="1" border class="ins-summary">
        <el-descriptions-item :label="t('knowledge.acl.target')">{{ insResult.targetLabel }}</el-descriptions-item>
        <el-descriptions-item :label="t('knowledge.acl.userLabel')">{{ insResult.userName }}</el-descriptions-item>
        <el-descriptions-item :label="t('knowledge.acl.levelLabel')">
          <el-tag size="small" :type="insResult.level > 0 ? 'success' : 'info'">
            {{ [t('knowledge.acl.levelNone'), t('knowledge.acl.levelRead'), t('knowledge.acl.levelEdit'), t('knowledge.acl.levelManage')][insResult.level] }}
          </el-tag>
        </el-descriptions-item>
      </el-descriptions>
      <el-table :data="traceRows" size="small" border>
        <el-table-column prop="label" :label="t('knowledge.acl.capabilities')" min-width="110" />
        <el-table-column :label="t('knowledge.acl.statusLabel')" width="85">
          <template #default="{ row }">
            <el-tag size="small" :type="row.allowed ? 'success' : 'danger'">
              {{ row.allowed ? t('knowledge.acl.pass') : t('knowledge.acl.fail') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('knowledge.acl.inheritSource')" min-width="200">
          <template #default="{ row }">
            <div>{{ row.sourceLabel }}</div>
            <div v-if="row.viaLabel" class="via-label">
              {{ row.viaLabel }} <el-tag v-if="row.inherited" size="small" type="info">{{ t('knowledge.acl.inheritYes') }}</el-tag>
            </div>
          </template>
        </el-table-column>
      </el-table>
    </template>
  </el-drawer>

  <!-- 按主体反查 -->
  <el-drawer v-model="subjVisible" :title="t('knowledge.acl.bySubjectTitle')" size="var(--bs-layout-drawer-md)">
    <el-form label-position="top">
      <el-form-item :label="t('knowledge.acl.subjectType')">
        <el-select v-model="subjForm.subjectType" style="width: 100%" @change="subjForm.subjectId = null">
          <el-option :label="t('knowledge.acl.user')" value="user" />
          <el-option :label="t('knowledge.acl.role')" value="role" />
          <el-option :label="t('knowledge.acl.dept')" value="dept" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.acl.subject')">
        <RemoteSelect
          :model-value="subjForm.subjectId"
          :fetch="fetchSubjects"
          @update:model-value="subjForm.subjectId = $event === null ? null : Number($event)"
        />
      </el-form-item>
      <el-button type="primary" :loading="subjLoading" style="width: 100%" @click="runBySubject">
        {{ t('knowledge.acl.query') }}
      </el-button>
    </el-form>

    <el-table v-if="subjRows.length" :data="subjRows" size="small" border class="subj-table">
      <el-table-column prop="targetLabel" :label="t('knowledge.acl.target')" min-width="160" />
      <el-table-column :label="t('knowledge.acl.effectLabel')" width="80">
        <template #default="{ row }">
          <el-tag size="small" :type="row.effect === 'deny' ? 'danger' : 'success'">
            {{ row.effect === 'deny' ? t('knowledge.acl.deny') : t('knowledge.acl.allow') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="t('common.action.operate')" width="90">
        <template #default="{ row }">
          <el-button link type="primary" @click="editFromSubject(row)">{{ t('common.action.edit') }}</el-button>
        </template>
      </el-table-column>
    </el-table>
  </el-drawer>
</template>

<style scoped>
.inline-tag {
  margin-right: var(--bs-space-1);
}

.more-caps {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.ins-summary {
  margin-top: var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
}

.via-label {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.subj-table {
  margin-top: var(--bs-space-4);
}
</style>
