<script setup lang="ts">
/**
 * 库存物料 —— **全站唯一的物料台账入口**（主数据 CRUD + 预警分析两个视图）。
 *
 * 此前同一张表 `/asset/items` 有两个页面、两套权限码：
 * - 「物料台账」`MaterialList.vue`（预警视角：呆滞 / 低库存页签 + 汇总条 + BOM 关联反查）；
 * - 「库存物料」`InventoryItemList.vue`（主数据 CRUD + 启用 / 停用页签）。
 * 两者数据同源、口径重叠，现已合并为本页的「基础档案 / 预警分析」视图切换，
 * `MaterialList.vue` 与 `asset:material:*` 权限码一并下线（菜单登记在
 * `seeds/init_data.py::REMOVED_MENUS`，后端端点统一收口到 `asset:item:*`）。
 *
 * 后端：`/api/v1/asset/items`（含呆滞预警字段与 `filters[stagnant|stagnant_level|warning|low_stock]`）。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { useDictOptions } from '@/composables/useDict'
import {
  createItem,
  deleteItem,
  exportItems,
  itemBomRefs,
  itemCounts,
  listItems,
  updateItem,
} from '@/api/asset'
import type { AssetItem, AssetItemBomRefs } from '@/api/types'
import { useDeptTree, useLocationOptions, useSupplierOptions, useWarehouseOptions } from '../composables/useAssetOptions'

defineOptions({ name: 'InventoryItemList' })

const { t } = useI18n()
const deptTree = useDeptTree()
const warehouseOpts = useWarehouseOptions()
const locationOpts = useLocationOptions()
const supplierOpts = useSupplierOptions()
const categoryDict = useDictOptions('stock_category')

/* ---------- 视图切换：基础档案（主数据） / 预警分析（呆滞·低库存） ---------- */
type ItemView = 'base' | 'alert'
const view = ref<ItemView>('base')

const searchModel = ref<Record<string, any>>({ q: '', category: '', level: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'asset.item.name', placeholderKey: 'common.form.placeholderSearch', width: 220 },
  {
    key: 'category',
    labelKey: 'asset.item.category',
    type: 'select',
    width: 160,
    options: categoryDict.opts.value,
  },
  {
    key: 'level',
    labelKey: 'asset.material.level',
    type: 'select',
    width: 160,
    options: [
      { label: t('asset.material.levelNormal'), value: 'normal' },
      { label: t('asset.material.levelSlow'), value: 'slow' },
      { label: t('asset.material.levelStagnant'), value: 'stagnant' },
      { label: t('asset.material.levelDead'), value: 'dead' },
    ],
  },
])

/** 基础档案视图：按启用状态分页签 */
const baseTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'enabled', labelKey: 'common.status.enabled', count: 0 },
  { value: 'disabled', labelKey: 'common.status.disabled', count: 0 },
])
/** 预警分析视图：all 全部 / warning 有预警 / lowStock 低库存 / stagnant 呆滞 */
const alertTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'warning', labelKey: 'asset.material.tabWarning', count: 0 },
  { value: 'lowStock', labelKey: 'asset.material.tabLowStock', count: 0 },
  { value: 'stagnant', labelKey: 'asset.material.tabStagnant', count: 0 },
])
const statusTabs = computed(() => (view.value === 'alert' ? alertTabs.value : baseTabs.value))

const counts = ref<Record<string, number>>({})
const stagnantCount = computed(() => Number(counts.value.stagnant ?? 0))
const lowStockCount = computed(() => Number(counts.value.lowStock ?? 0))
const stagnantAmountTotal = computed(() => Number(counts.value.stagnantAmount ?? 0))

async function loadCounts() {
  try {
    const data = (await itemCounts()) ?? {}
    counts.value = data
    for (const tab of [...baseTabs.value, ...alertTabs.value]) {
      tab.count = Number(data[tab.value] ?? 0)
    }
  } catch {
    /* counts optional */
  }
}

onMounted(() => void loadCounts())

/** 页签 + 搜索项 → 后端筛选参数（预警维度是后置过滤，列表与导出共用同一口径） */
function buildFilters(tab: string) {
  const filters: Record<string, string> = {}
  if (searchModel.value.category) filters.category = searchModel.value.category
  if (searchModel.value.level) filters.stagnant_level = searchModel.value.level
  if (view.value === 'alert') {
    if (tab === 'warning') filters.warning = '1'
    else if (tab === 'lowStock') filters.low_stock = '1'
    else if (tab === 'stagnant') filters.stagnant = '1'
  }
  return filters
}

/** 预警视图的页签值不是 `Item.status`，**不能**当 `status` 传下去（否则被状态白名单过滤成空集） */
function statusParam(tab: string) {
  return view.value === 'base' && tab !== 'all' ? tab : undefined
}

const list = useListPage<AssetItem>({
  fetch: async (params) => {
    const tab = String(params.status ?? 'all')
    const data = await listItems({
      page: Number(params.page ?? 1),
      size: Number(params.size ?? 20),
      q: searchModel.value.q || undefined,
      sort: (params.sort as string) || undefined,
      status: statusParam(tab),
      filters: buildFilters(tab),
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) => {
    const tab = String(params.status ?? 'all')
    return exportItems({
      q: searchModel.value.q || undefined,
      sort: (params.sort as string) || undefined,
      status: statusParam(tab),
      filters: buildFilters(tab),
    })
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

function switchView(next: ItemView) {
  if (view.value === next) return
  view.value = next
  list.setStatus('all')
}

const baseColumns: ListColumn[] = [
  { prop: 'code', labelKey: 'asset.item.code', width: 140, fixed: 'left', sortable: 'code' },
  { prop: 'name', labelKey: 'asset.item.name', minWidth: 160, sortable: 'name' },
  { prop: 'spec', labelKey: 'asset.item.spec', minWidth: 140 },
  { prop: 'unit', labelKey: 'asset.item.unit', width: 80 },
  { prop: 'category', labelKey: 'asset.item.category', width: 110 },
  { prop: 'unitPrice', labelKey: 'asset.item.unitPrice', width: 110, align: 'right', sortable: 'unit_price' },
  { prop: 'safetyStock', labelKey: 'asset.item.safetyStock', width: 110, align: 'right' },
  { prop: 'qtyOnHand', labelKey: 'asset.item.qtyOnHand', width: 110, align: 'right' },
  { prop: 'lowStock', labelKey: 'asset.item.lowStock', width: 110 },
  { prop: 'supplierName', labelKey: 'asset.item.supplier', minWidth: 140 },
  { prop: 'status', labelKey: 'common.form.status', width: 100, sortable: 'status' },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

const alertColumns: ListColumn[] = [
  { prop: 'code', labelKey: 'asset.item.code', width: 140, fixed: 'left', sortable: 'code' },
  { prop: 'name', labelKey: 'asset.item.name', minWidth: 160, sortable: 'name' },
  { prop: 'spec', labelKey: 'asset.item.spec', minWidth: 130 },
  { prop: 'unit', labelKey: 'asset.item.unit', width: 80 },
  { prop: 'category', labelKey: 'asset.item.category', width: 110 },
  { prop: 'qtyOnHand', labelKey: 'asset.item.qtyOnHand', width: 110, align: 'right' },
  { prop: 'unitPrice', labelKey: 'asset.item.unitPrice', width: 110, align: 'right', sortable: 'unit_price' },
  { prop: 'stagnantLevel', labelKey: 'asset.material.level', width: 110 },
  { prop: 'idleDays', labelKey: 'asset.material.idleDays', width: 110, align: 'right' },
  { prop: 'lastMoveAt', labelKey: 'asset.material.lastMoveAt', width: 160 },
  { prop: 'stagnantAmount', labelKey: 'asset.material.stagnantAmount', width: 130, align: 'right' },
  { prop: 'warning', labelKey: 'asset.material.warning', width: 100 },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

const columns = computed(() => (view.value === 'alert' ? alertColumns : baseColumns))

function categoryLabel(value: unknown) {
  const v = String(value ?? '')
  return categoryDict.opts.value.find((x) => x.value === v)?.label || v || '-'
}

function levelType(level: unknown): 'success' | 'warning' | 'danger' | 'info' {
  switch (String(level)) {
    case 'slow':
      return 'warning'
    case 'stagnant':
    case 'dead':
      return 'danger'
    case 'normal':
      return 'success'
    default:
      return 'info'
  }
}

function rowActions(_row: AssetItem): ActionItem[] {
  if (view.value === 'alert') {
    return [{ key: 'bom', tip: 'asset.material.bomRefs', icon: 'Files' }]
  }
  return [
    { key: 'edit', tip: 'common.action.edit', perm: 'asset:item:edit' },
    { key: 'delete', tip: 'common.action.delete', perm: 'asset:item:delete', dangerRequest: () => ({ title: pickTitle(_row), remove: () => deleteItem(_row.id), onDone: async () => { await list.refresh(); }, }) },
  ]
}

function onRowAction(key: string, row: AssetItem) {
  if (key === 'edit') openEdit(row)
  else if (key === 'delete') void remove(row)
  else if (key === 'bom') void openBomRefs(row.id)
}

/* ---------- BOM 关联抽屉（预警分析视图） ---------- */
const refsVisible = ref(false)
const refsLoading = ref(false)
const refs = ref<AssetItemBomRefs | null>(null)

async function openBomRefs(id: number) {
  refsVisible.value = true
  refsLoading.value = true
  try {
    refs.value = await itemBomRefs(id)
  } catch {
    refs.value = null
  } finally {
    refsLoading.value = false
  }
}

/* ---------- form ---------- */
const dialogVisible = ref(false)
const dialogTitle = ref('')
const formRef = ref<FormInstance>()
const saving = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({
  code: '',
  name: '',
  spec: '',
  unit: '',
  category: '',
  unitPrice: null as number | null,
  safetyStock: 0,
  maxStock: 0,
  stagnantDays: 90,
  defaultWarehouseId: null as number | null,
  defaultLocationId: null as number | null,
  supplierId: null as number | null,
  manufacturer: '',
  deptId: null as number | null,
  remark: '',
  status: 'enabled',
  version: null as number | null,
})

function openCreate() {
  editingId.value = null
  dialogTitle.value = t('asset.item.create')
  Object.assign(form, {
    code: '',
    name: '',
    spec: '',
    unit: '',
    category: '',
    unitPrice: null,
    safetyStock: 0,
    maxStock: 0,
    stagnantDays: 90,
    defaultWarehouseId: null,
    defaultLocationId: null,
    supplierId: null,
    manufacturer: '',
    deptId: null,
    remark: '',
    status: 'enabled',
    version: null,
  })
  void supplierOpts.search('')
  dialogVisible.value = true
}

function openEdit(row: AssetItem) {
  editingId.value = row.id
  dialogTitle.value = t('asset.item.edit')
  Object.assign(form, {
    code: row.code,
    name: row.name,
    spec: row.spec,
    unit: row.unit,
    category: row.category,
    unitPrice: row.unitPrice,
    safetyStock: row.safetyStock,
    maxStock: row.maxStock,
    stagnantDays: row.stagnantDays ?? 90,
    defaultWarehouseId: row.defaultWarehouseId ?? null,
    defaultLocationId: row.defaultLocationId ?? null,
    supplierId: row.supplierId ?? null,
    manufacturer: row.manufacturer,
    deptId: row.deptId ?? null,
    remark: row.remark,
    status: row.status,
    version: row.version,
  })
  dialogVisible.value = true
}

async function save() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return
  saving.value = true
  try {
    if (editingId.value) await updateItem(editingId.value, { ...form })
    else await createItem({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    dialogVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}

async function remove(row: AssetItem) {
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await deleteItem(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}
</script>

<template>
  <ListPage :title="t('asset.item.title')" :loading="list.loading.value">
    <template #actions>
      <el-radio-group :model-value="view" size="default" @update:model-value="switchView($event as ItemView)">
        <el-radio-button value="base">{{ t('asset.item.viewBase') }}</el-radio-button>
        <el-radio-button value="alert">{{ t('asset.item.viewAlert') }}</el-radio-button>
      </el-radio-group>
      <el-button
        v-if="view === 'base'"
        v-permission="'asset:item:create'"
        type="primary"
        @click="openCreate"
      >
        {{ t('asset.item.create') }}
      </el-button>
      <ExportButton v-permission="'asset:item:list:export'" :export-fn="() => list.exportList()" />
    </template>

    <template #searchBar>
      <SearchBar
        v-model="searchModel"
        :fields="searchFields"
        @search="list.search()"
        @reset="searchModel = { q: '', category: '', level: '' }; list.reset()"
      />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus($event)"
      />
    </template>

    <template v-if="view === 'alert'" #toolbar>
      <div class="summary-bar">
        <span class="summary-item">
          {{ t('asset.material.stagnantTotal') }}
          <b>{{ stagnantCount }}</b>
        </span>
        <span class="summary-item">
          {{ t('asset.material.lowStockTotal') }}
          <b>{{ lowStockCount }}</b>
        </span>
        <span class="summary-item">
          {{ t('asset.material.stagnantAmountTotal') }}
          <b>{{ stagnantAmountTotal }}</b>
        </span>
      </div>
    </template>

    <template #table>
      <ListTable
        :columns="columns"
        :data="list.items.value"
        :loading="list.loading.value"
        :total="list.total.value"
        :page="Number(list.query.page)"
        :size="Number(list.query.size)"
        row-key="id"
        @update:page="list.setPage"
        @update:size="list.setSize"
        @sort-change="list.onSortChange"
      >
        <template #code="{ row }">
          <el-button v-if="view === 'base'" link type="primary" @click="openEdit(row)">{{ row.code }}</el-button>
          <span v-else class="code-cell">{{ row.code }}</span>
        </template>
        <template #category="{ row }">{{ categoryLabel(row.category) }}</template>
        <template #lowStock="{ row }">
          <el-tag v-if="row.lowStock" type="warning" size="small" effect="light" round>
            {{ t('asset.common.lowStock') }}
          </el-tag>
          <span v-else>{{ t('asset.common.normalStock') }}</span>
        </template>
        <template #stagnantLevel="{ row }">
          <el-tag :type="levelType(row.stagnantLevel)" size="small" effect="light" round>
            {{ row.stagnantLevelText || row.stagnantLevel }}
          </el-tag>
        </template>
        <template #warning="{ row }">
          <el-tag v-if="row.warning" type="danger" size="small" effect="light" round>
            {{ t('asset.material.hasWarning') }}
          </el-tag>
          <span v-else>{{ t('asset.material.noWarning') }}</span>
        </template>
        <template #status="{ row }">
          <StatusTag :status="String(row.status)" i18n-prefix="asset.status" />
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="110" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar
                :actions="rowActions(row)"
                @select="(k) => onRowAction(k, row)"
              />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog v-model="dialogVisible" :title="dialogTitle" width="var(--bs-layout-dialog-lg)" append-to-body>
    <el-form ref="formRef" :model="form" label-width="120px">
      <el-row :gutter="12">
        <el-col :span="12">
          <!-- 0.61.0：编码自动发放（WL 前缀），创建/编辑均不可输入 -->
          <el-form-item :label="t('asset.item.code')">
            <el-input
              :model-value="form.code"
              disabled
              :placeholder="editingId ? '' : t('asset.item.codeAuto')"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.name')" prop="name" :rules="[{ required: true, message: t('common.form.required') }]">
            <el-input v-model="form.name" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.spec')">
            <el-input v-model="form.spec" :maxlength="255" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.unit')">
            <el-input v-model="form.unit" :maxlength="16" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.category')">
            <el-select v-model="form.category" clearable style="width: 100%">
              <el-option v-for="o in categoryDict.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.unitPrice')">
            <el-input-number v-model="form.unitPrice" :min="0" :precision="2" :controls="false" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.safetyStock')">
            <el-input-number v-model="form.safetyStock" :min="0" :precision="2" :controls="false" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.maxStock')">
            <el-input-number v-model="form.maxStock" :min="0" :precision="2" :controls="false" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.stagnantDays')">
            <el-input-number v-model="form.stagnantDays" :min="0" :max="3650" :precision="0" :controls="false" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.defaultWarehouse')">
            <el-select v-model="form.defaultWarehouseId" clearable style="width: 100%">
              <el-option v-for="o in warehouseOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.defaultLocation')">
            <el-select v-model="form.defaultLocationId" clearable style="width: 100%">
              <el-option v-for="o in locationOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.supplier')">
            <el-select
              v-model="form.supplierId"
              clearable
              filterable
              remote
              :remote-method="(q: string) => supplierOpts.search(q)"
              :loading="supplierOpts.loading.value"
              style="width: 100%"
            >
              <el-option v-for="o in supplierOpts.opts.value" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.manufacturer')">
            <el-input v-model="form.manufacturer" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('asset.item.dept')">
            <el-tree-select
              v-model="form.deptId"
              :data="deptTree.deptTree.value"
              :props="{ label: 'name', value: 'id', children: 'children' }"
              check-strictly
              clearable
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('common.form.status')">
            <el-radio-group v-model="form.status">
              <el-radio value="enabled">{{ t('common.form.enabled') }}</el-radio>
              <el-radio value="disabled">{{ t('common.form.disabled') }}</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('asset.item.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <el-drawer v-model="refsVisible" size="var(--bs-layout-drawer-md)" :title="t('asset.material.bomRefs')">
    <div v-loading="refsLoading" class="drawer-body">
      <template v-if="refs">
        <el-descriptions :column="1" border size="small">
          <el-descriptions-item :label="t('asset.common.code')">{{ refs.itemCode }}</el-descriptions-item>
          <el-descriptions-item :label="t('asset.item.name')">{{ refs.itemName }}</el-descriptions-item>
        </el-descriptions>

        <div class="section-title">{{ t('asset.material.asParent') }}</div>
        <el-table v-if="refs.asParent?.length" :data="refs.asParent" border stripe size="small">
          <el-table-column :label="t('asset.bom.bomNo')" prop="bomNo" min-width="140" />
          <el-table-column :label="t('asset.bom.version')" prop="version" width="90" />
          <el-table-column :label="t('asset.bom.lineCount')" prop="lineCount" width="90" align="right" />
          <el-table-column :label="t('common.form.status')" width="100">
            <template #default="{ row }">
              <StatusTag :status="String(row.status)" i18n-prefix="asset.status" />
            </template>
          </el-table-column>
        </el-table>
        <el-empty v-else :description="t('asset.material.noBom')" :image-size="60" />

        <div class="section-title">{{ t('asset.material.asChild') }}</div>
        <el-table v-if="refs.asChild?.length" :data="refs.asChild" border stripe size="small">
          <el-table-column :label="t('asset.bom.bomNo')" prop="bomNo" min-width="140" />
          <el-table-column :label="t('asset.bom.parentName')" prop="parentItemName" min-width="140" />
          <el-table-column :label="t('asset.bom.version')" prop="version" width="90" />
          <el-table-column :label="t('asset.bom.unitQty')" prop="qty" width="90" align="right" />
          <el-table-column :label="t('asset.bom.position')" prop="position" width="110" />
        </el-table>
        <el-empty v-else :description="t('asset.material.noBom')" :image-size="60" />
      </template>
    </div>
  </el-drawer>
</template>

<style scoped>
.summary-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-4);
  width: 100%;
  padding: var(--bs-space-2) var(--bs-layout-content-padding);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.summary-item b {
  color: var(--bs-color-fg-default);
  margin-left: var(--bs-space-1);
}

.code-cell {
  font-family: var(--bs-font-family-mono, monospace);
}

.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}
</style>
