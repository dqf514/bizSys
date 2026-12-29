<script setup lang="ts">
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import { useListPage } from '@/composables/useListPage'
import { useDictOptions } from '@/composables/useDict'
import {
  listRoles,
  createRole,
  updateRole,
  deleteRole,
  grantRoleMenus,
  menuTree,
  getRoleNavPreset,
  saveRoleNavPreset,
} from '@/api/admin'
import type { MenuNode, Role } from '@/api/types'

defineOptions({ name: 'RoleList' })

const { t } = useI18n()
const { opts: centerDictOpts } = useDictOptions('biz_center')

const searchModel = ref<Record<string, any>>({ q: '' })
const searchFields: SearchField[] = [{ key: 'q', labelKey: 'admin.role.name', width: 200 }]

const list = useListPage<Role>({
  fetch: async (params) => {
    const data = await listRoles({ ...params, q: searchModel.value.q || undefined })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
})

const columns: ListColumn[] = [
  { prop: 'code', labelKey: 'admin.role.code', width: 140, sortable: 'code' },
  { prop: 'name', labelKey: 'admin.role.name', minWidth: 140, sortable: 'name' },
  { prop: 'dataScope', labelKey: 'admin.role.dataScope', width: 120 },
  // 访客预约资格（0.85.0）：公司访客逻辑「商务人员不可作开车访客预约人」按角色识别
  { prop: 'visitBookScope', labelKey: 'admin.role.visitBookScope', width: 130, slot: 'visitBookScope' },
  { prop: 'centerScope', labelKey: 'admin.role.centerScope', minWidth: 150, slot: 'centerScope' },
  { prop: 'status', labelKey: 'common.form.status', width: 100, sortable: 'status' },
  { prop: 'remark', labelKey: 'admin.role.remark', minWidth: 160 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

function dataScopeLabel(v: string) {
  if (v === 'dept') return t('admin.role.scopeDept')
  if (v === 'self') return t('admin.role.scopeSelf')
  return t('admin.role.scopeAll')
}

function bookScopeLabel(scope: string): string {
  const key = scope === 'no_vehicle' ? 'admin.role.bookScopeNoVehicle' : scope === 'none' ? 'admin.role.bookScopeNone' : 'admin.role.bookScopeAll'
  return t(key)
}

function rowActions(row: Role): ActionItem[] {
  return [
    { key: 'grant', tip: 'admin.role.grantMenus', icon: 'Key', perm: 'admin:role:edit' },
    { key: 'preset', tip: 'admin.role.navPreset', icon: 'Star', perm: 'admin:role:edit' },
    { key: 'edit', tip: 'common.action.edit', perm: 'admin:role:edit' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'admin:role:delete',
      dangerRequest: () => ({
        title: pickTitle(row),
        remove: () => deleteRole(row.id),
        onDone: async () => {
          await list.refresh()
        },
      }),
    },
  ]
}

function onRowAction(key: string, row: Role) {
  if (key === 'grant') void openGrant(row)
  else if (key === 'preset') void openPreset(row)
  else if (key === 'edit') openEdit(row)
  else if (key === 'delete') void remove(row)
}

const dialogVisible = ref(false)
const grantVisible = ref(false)
const dialogTitle = ref('')
const formRef = ref<FormInstance>()
const saving = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({
  code: '',
  name: '',
  dataScope: 'all',
  status: 'enabled',
  visitBookScope: 'all',
  centerScopeList: [] as string[],
  remark: '',
})

function centerScopeLabels(csv?: string): string {
  const codes = (csv || '').split(',').filter(Boolean)
  if (!codes.length) return '-'
  return codes
    .map((c) => centerDictOpts.value.find((o) => o.value === c)?.label || c)
    .join(', ')
}

function rolePayload() {
  const { centerScopeList, ...rest } = form
  return { ...rest, centerScope: centerScopeList.join(',') }
}

const menuTreeData = ref<MenuNode[]>([])
const checkedMenuIds = ref<number[]>([])
const grantRoleId = ref<number | null>(null)

function openCreate() {
  editingId.value = null
  dialogTitle.value = t('admin.role.create')
  Object.assign(form, { code: '', name: '', dataScope: 'all', status: 'enabled', visitBookScope: 'all', centerScopeList: [], remark: '' })
  dialogVisible.value = true
}

function openEdit(row: Role) {
  editingId.value = row.id
  dialogTitle.value = t('admin.role.edit')
  Object.assign(form, {
    code: row.code,
    name: row.name,
    dataScope: row.dataScope,
    status: row.status,
    visitBookScope: row.visitBookScope || 'all',
    centerScopeList: (row.centerScope || '').split(',').filter(Boolean),
    remark: row.remark ?? '',
  })
  dialogVisible.value = true
}

async function save() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return
  saving.value = true
  try {
    if (editingId.value) await updateRole(editingId.value, rolePayload())
    else await createRole(rolePayload())
    ElMessage.success(t('common.message.saveSuccess'))
    dialogVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}

async function remove(row: Role) {
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteRole(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

async function openGrant(row: Role) {
  grantRoleId.value = row.id
  checkedMenuIds.value = [...(row.menuIds ?? [])]
  try {
    menuTreeData.value = await menuTree(true)
  } catch {
    menuTreeData.value = []
  }
  grantVisible.value = true
}

async function saveGrant() {
  if (!grantRoleId.value) return
  saving.value = true
  try {
    await grantRoleMenus(grantRoleId.value, checkedMenuIds.value)
    ElMessage.success(t('common.message.saveSuccess'))
    grantVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}

function onTreeCheck(_data: unknown, info: { checkedKeys: number[]; checkedNodes?: unknown }) {
  checkedMenuIds.value = info.checkedKeys ?? []
}

/* ---------- 导航预设（0.41.0）：默认展开分区 + 默认常用页，角色级配置、全员共享 ---------- */

const presetVisible = ref(false)
const presetRoleId = ref<number | null>(null)
const presetZone = ref('')
const presetFavorites = ref<string[]>([])
const presetTree = ref<MenuNode[]>([])

function menuLabel(node: MenuNode) {
  return node.titleKey ? t(node.titleKey) : node.name
}

/**
 * 只保留**该角色已授权**的可见页面（目录按需保留）。
 * 预设是「角色级配置」，给角色配它自己都看不到的页面没有意义 —— 服务端 `/auth/me`
 * 也会再按可见菜单过滤一道，这里只是让弹窗别列出一堆配了也下发不了的页面。
 */
function pruneTree(nodes: MenuNode[], allowed: Set<number>): MenuNode[] {
  const out: MenuNode[] = []
  for (const node of nodes) {
    if (node.visible === 0) continue
    if (node.menuType === 'menu') {
      if (node.path && allowed.has(node.id)) out.push(node)
      continue
    }
    const children = pruneTree(node.children ?? [], allowed)
    if (children.length) out.push({ ...node, children })
  }
  return out
}

/** 默认展开分区候选：顶层业务分区（目录）；系统管理区固定在侧栏底部，不能作为展开分区 */
const presetZoneOptions = computed(() =>
  presetTree.value
    .filter((n) => n.menuType === 'dir' && (n.children?.length ?? 0) > 0)
    .map((n) => ({ value: n.name, label: menuLabel(n) })),
)

/** 默认常用页候选：按顶层分区分组（树已按角色授权裁剪过） */
const presetPageGroups = computed(() => {
  const groups: { label: string; options: { value: string; label: string }[] }[] = []
  const walk = (nodes: MenuNode[], out: { value: string; label: string }[]) => {
    for (const node of nodes) {
      if (node.menuType === 'menu' && node.path) out.push({ value: node.path, label: menuLabel(node) })
      else if (node.children?.length) walk(node.children, out)
    }
    return out
  }
  for (const top of presetTree.value) {
    // 顶层独立菜单（工作台）也可能是收藏项，所以从自身开始走而不是只看 children
    const options = walk([top], [])
    if (options.length) groups.push({ label: menuLabel(top), options })
  }
  return groups
})

async function openPreset(row: Role) {
  presetRoleId.value = row.id
  presetZone.value = ''
  presetFavorites.value = []
  presetTree.value = []
  try {
    const [tree, preset] = await Promise.all([menuTree(false), getRoleNavPreset(row.id)])
    presetTree.value = pruneTree(tree, new Set(row.menuIds ?? []))
    presetZone.value = preset.openZone ?? ''
    presetFavorites.value = [...(preset.favorites ?? [])]
  } catch {
    /* http notifies */
  }
  presetVisible.value = true
}

async function savePreset() {
  if (!presetRoleId.value) return
  saving.value = true
  try {
    await saveRoleNavPreset(presetRoleId.value, {
      openZone: presetZone.value,
      favorites: presetFavorites.value,
    })
    ElMessage.success(t('common.message.saveSuccess'))
    presetVisible.value = false
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <ListPage :title="t('admin.role.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'admin:role:create'" type="primary" @click="openCreate">
        {{ t('admin.role.create') }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search()" @reset="searchModel = {}; list.reset()" />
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
        @sort-change="list.onSortChange"
      >
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="160" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" :max-inline="4" @select="(k) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
        <template #dataScope="{ row }">
          {{ dataScopeLabel(row.dataScope) }}
        </template>
        <template #status="{ row }">
          {{ row.status === 'enabled' ? t('admin.role.scopeEnabledText') : t('admin.role.scopeDisabledText') }}
        </template>
        <template #visitBookScope="{ row }">
          {{ bookScopeLabel(row.visitBookScope) }}
        </template>
        <template #centerScope="{ row }">
          {{ centerScopeLabels(row.centerScope) }}
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="dialogVisible" :title="dialogTitle" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form ref="formRef" :model="form" label-width="110px">
      <el-form-item :label="t('admin.role.code')" prop="code" :rules="[{ required: true, message: t('common.form.required') }]">
        <el-input v-model="form.code" />
      </el-form-item>
      <el-form-item :label="t('admin.role.name')" prop="name" :rules="[{ required: true, message: t('common.form.required') }]">
        <el-input v-model="form.name" />
      </el-form-item>
      <el-form-item :label="t('admin.role.dataScope')">
        <el-select v-model="form.dataScope" style="width: 100%">
          <el-option :label="t('admin.role.scopeAll')" value="all" />
          <el-option :label="t('admin.role.scopeDept')" value="dept" />
          <el-option :label="t('admin.role.scopeSelf')" value="self" />
        </el-select>
        <div class="role-scope-tip">{{ t('admin.role.dataScopeTip') }}</div>
      </el-form-item>
      <el-form-item :label="t('admin.role.visitBookScope')">
        <el-select v-model="form.visitBookScope" style="width: 100%">
          <el-option :label="t('admin.role.bookScopeAll')" value="all" />
          <el-option :label="t('admin.role.bookScopeNoVehicle')" value="no_vehicle" />
          <el-option :label="t('admin.role.bookScopeNone')" value="none" />
        </el-select>
        <div class="preset-empty">{{ t('admin.role.visitBookScopeTip') }}</div>
      </el-form-item>
      <el-form-item :label="t('admin.role.centerScope')">
        <el-select
          v-model="form.centerScopeList"
          multiple
          clearable
          collapse-tags
          :placeholder="t('admin.role.centerScopePlaceholder')"
          style="width: 100%"
        >
          <el-option v-for="o in centerDictOpts" :key="o.value" :label="o.label" :value="o.value" />
        </el-select>
        <div class="preset-empty">{{ t('admin.role.centerScopeTip') }}</div>
      </el-form-item>
      <el-form-item :label="t('common.form.status')">
        <el-radio-group v-model="form.status">
          <el-radio value="enabled">{{ t('common.form.enabled') }}</el-radio>
          <el-radio value="disabled">{{ t('common.form.disabled') }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t('admin.role.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="grantVisible" :title="t('admin.role.menuTree')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-tree
      :data="menuTreeData"
      node-key="id"
      show-checkbox
      default-expand-all
      :props="{ label: 'name', children: 'children' }"
      :default-checked-keys="checkedMenuIds"
      @check="onTreeCheck"
    />
    <template #footer>
      <el-button @click="grantVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="saveGrant">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog v-model="presetVisible" :title="t('admin.role.navPreset')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-alert :title="t('admin.role.navPresetTip')" type="info" :closable="false" show-icon />
    <el-form label-width="110px" label-position="top">
      <el-form-item :label="t('admin.role.navPresetZone')">
        <el-select v-model="presetZone" clearable style="width: 100%">
          <el-option :label="t('admin.role.navPresetZoneEmpty')" value="" />
          <el-option v-for="z in presetZoneOptions" :key="z.value" :label="z.label" :value="z.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('admin.role.navPresetFavorites')">
        <el-select
          v-model="presetFavorites"
          multiple
          filterable
          collapse-tags
          collapse-tags-tooltip
          :multiple-limit="20"
          style="width: 100%"
        >
          <el-option-group v-for="group in presetPageGroups" :key="group.label" :label="group.label">
            <el-option v-for="opt in group.options" :key="opt.value" :label="opt.label" :value="opt.value" />
          </el-option-group>
        </el-select>
        <div v-if="!presetPageGroups.length" class="preset-empty">{{ t('admin.role.navPresetNoPage') }}</div>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="presetVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="savePreset">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.role-scope-tip {
  margin-top: 6px;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.preset-empty {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}
</style>
