<script setup lang="ts">
/**
 * 货运车辆登记（0.87.0）：双墩路大门 —— 发货人 H5 登记 → 门岗留存（司机证件/手机）→
 * 收货人带车入园 → 离场。门岗动作复用 `visitor:visit:checkin`。
 *
 * 列表查看统一（0.73.0）：首列（单号）即入口 → 右侧抽屉。
 */
import { computed, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import {
  cancelFreight,
  createFreight,
  deleteFreight,
  depositFreight,
  escortFreight,
  freightCounts,
  leaveFreight,
  listFreights,
} from '@/api/visitor'
import type { FreightRecord } from '@/api/types'

defineOptions({ name: 'FreightList' })

const { t } = useI18n()

const searchModel = ref<Record<string, unknown>>({ q: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'visitor.freight.searchName', placeholderKey: 'visitor.freight.placeholderName', width: 280 },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'visitor.freight.countAll', count: 0 },
  { value: 'registered', labelKey: 'visitor.freight.statusRegistered', count: 0 },
  { value: 'escorted', labelKey: 'visitor.freight.statusEscorted', count: 0 },
  { value: 'left', labelKey: 'visitor.freight.statusLeft', count: 0 },
  { value: 'cancelled', labelKey: 'visitor.freight.statusCancelled', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  try {
    counts.value = (await freightCounts()) ?? {}
    for (const tab of statusTabs.value) tab.count = counts.value[tab.value] ?? 0
  } catch {
    /* counts optional */
  }
}

const list = useListPage<FreightRecord>({
  fetch: async (params) => {
    const data = await listFreights({ ...params, q: String(searchModel.value.q ?? '') || undefined })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'freightNo', labelKey: 'visitor.freight.freightNo', width: 175, fixed: 'left', slot: 'freightNo' },
  { prop: 'shipperCompany', labelKey: 'visitor.freight.shipperCompany', minWidth: 160 },
  { prop: 'goodsName', labelKey: 'visitor.freight.goodsName', minWidth: 140 },
  { prop: 'plateNo', labelKey: 'visitor.freight.plateNo', width: 110 },
  { prop: 'receiverName', labelKey: 'visitor.freight.receiverName', width: 100 },
  { prop: 'deposit', labelKey: 'visitor.freight.deposit', width: 150, slot: 'deposit' },
  { prop: 'status', labelKey: 'visitor.freight.status', width: 100, slot: 'status' },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160 },
]

function rowActions(row: FreightRecord): ActionItem[] {
  const acts: ActionItem[] = []
  if (row.status === 'registered') {
    acts.push({ key: 'deposit', tip: 'visitor.freight.depositAction', icon: 'Postcard', perm: 'visitor:visit:checkin' })
    acts.push({ key: 'escort', tip: 'visitor.freight.escort', icon: 'Van', perm: 'visitor:visit:checkin' })
    acts.push({
      key: 'cancel',
      tip: 'visitor.freight.cancel',
      icon: 'CircleClose',
      perm: 'visitor:freight:edit',
    })
  }
  if (row.status === 'escorted') {
    acts.push({ key: 'leave', tip: 'visitor.freight.leave', icon: 'Switch', perm: 'visitor:visit:checkin' })
  }
  acts.push({
    key: 'delete',
    tip: 'common.action.delete',
    icon: 'Delete',
    danger: true,
    perm: 'visitor:freight:delete',
    dangerRequest: () => ({
      title: pickTitle(row),
      remove: () => deleteFreight(row.id),
      onDone: async () => {
        await list.refresh()
      },
    }),
  })
  return acts
}

function onRowAction(key: string, row: FreightRecord) {
  if (key === 'deposit') openDeposit(row)
  else if (key === 'escort') void doEscort(row)
  else if (key === 'leave') void doLeave(row)
  else if (key === 'cancel') void doCancel(row)
}

/* ---------------- 详情抽屉（首列入口） ---------------- */

const detailVisible = ref(false)
const detail = ref<FreightRecord | null>(null)

function openDetail(row: FreightRecord) {
  detail.value = row
  detailVisible.value = true
}

/* ---------------- 门岗留存 ---------------- */

const depositVisible = ref(false)
const depositRow = ref<FreightRecord | null>(null)
const depositForm = reactive({ docType: '', docNo: '', docDeposited: false, phoneDeposited: false })
const depositSaving = ref(false)

function openDeposit(row: FreightRecord) {
  depositRow.value = row
  Object.assign(depositForm, {
    docType: row.docType || '',
    docNo: '',
    docDeposited: row.docDeposited,
    phoneDeposited: row.phoneDeposited,
  })
  depositVisible.value = true
}

async function saveDeposit() {
  const row = depositRow.value
  if (!row) return
  const docType = depositForm.docType || ''
  const docNo = depositForm.docNo.trim()
  // 只提交本次真正变化的项（后端「传了才动」；重复提交会刷新留存时间/重复留痕）
  const payload: { docType?: string; docNo?: string; docDeposited?: boolean; phoneDeposited?: boolean } = {}
  if (docType && docType !== (row.docType || '')) payload.docType = docType
  if (docNo) payload.docNo = docNo
  if (depositForm.docDeposited !== !!row.docDeposited) payload.docDeposited = depositForm.docDeposited
  if (depositForm.phoneDeposited !== !!row.phoneDeposited) payload.phoneDeposited = depositForm.phoneDeposited
  if (!Object.keys(payload).length) {
    depositVisible.value = false
    return
  }
  // 留存证件必须同时有证件类型与号码（接车闸门依赖这两个标志）
  if (payload.docDeposited === true) {
    const hasType = !!(docType || row.docType)
    const hasNo = !!(docNo || row.docNo)
    if (!hasType || !hasNo) {
      ElMessage.warning(t('visitor.freight.docRequired'))
      return
    }
  }
  depositSaving.value = true
  try {
    await depositFreight(row.id, payload)
    ElMessage.success(t('common.message.saveSuccess'))
    depositVisible.value = false
    await list.refresh()
  } catch {
    /* http notifies */
  } finally {
    depositSaving.value = false
  }
}

/* ---------------- 流转动作 ---------------- */

async function doEscort(row: FreightRecord) {
  try {
    await ElMessageBox.confirm(t('visitor.freight.escortConfirm'), t('visitor.freight.escort'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await escortFreight(row.id)
    ElMessage.success(t('visitor.freight.escortDone'))
    await list.refresh()
  } catch {
    /* http notifies（未留存全会被拒） */
  }
}

async function doLeave(row: FreightRecord) {
  try {
    await ElMessageBox.confirm(t('visitor.freight.leaveConfirm'), t('visitor.freight.leave'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await leaveFreight(row.id)
    ElMessage.success(t('visitor.freight.leaveDone'))
    await list.refresh()
  } catch {
    /* http notifies */
  }
}

async function doCancel(row: FreightRecord) {
  let remark = ''
  try {
    const r = await ElMessageBox.prompt(t('visitor.freight.cancelConfirm'), t('visitor.freight.cancel'), {
      type: 'warning',
      inputPlaceholder: t('visitor.freight.cancelRemark'),
      inputValidator: () => true,
    })
    remark = r.value || ''
  } catch {
    return
  }
  try {
    await cancelFreight(row.id, remark)
    ElMessage.success(t('common.message.saveSuccess'))
    await list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------------- 内网录入（代录兜底） ---------------- */

const createVisible = ref(false)
const createSaving = ref(false)
const createForm = reactive({
  shipperCompany: '',
  shipperName: '',
  shipperPhone: '',
  goodsName: '',
  receiverName: '',
  receiverDept: '',
  plateNo: '',
  driverName: '',
  driverPhone: '',
  remark: '',
})

function openCreate() {
  Object.assign(createForm, {
    shipperCompany: '',
    shipperName: '',
    shipperPhone: '',
    goodsName: '',
    receiverName: '',
    receiverDept: '',
    plateNo: '',
    driverName: '',
    driverPhone: '',
    remark: '',
  })
  createVisible.value = true
}

async function saveCreate() {
  createSaving.value = true
  try {
    await createFreight({ ...createForm })
    ElMessage.success(t('common.message.saveSuccess'))
    createVisible.value = false
    await list.refresh()
  } catch {
    /* http notifies */
  } finally {
    createSaving.value = false
  }
}
</script>

<template>
  <ListPage :title="t('visitor.freight.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'visitor:freight:create'" @click="openCreate">
        {{ t('visitor.freight.create') }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search()" @reset="searchModel = { q: '' }; list.reset()" />
    </template>

    <template #statusTabs>
      <StatusTabs :tabs="statusTabs" :model-value="String(list.query.status || 'all')" @update:model-value="list.setStatus($event)" />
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
        <template #freightNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.freightNo }}</el-button>
        </template>
        <template #deposit="{ row }">
          <div class="freight-deposit">
            <el-tag size="small" :type="row.docDeposited ? 'success' : 'info'" effect="plain">
              {{ t('visitor.freight.docDeposit') }}
            </el-tag>
            <el-tag size="small" :type="row.phoneDeposited ? 'success' : 'info'" effect="plain">
              {{ t('visitor.freight.phoneDeposit') }}
            </el-tag>
          </div>
        </template>
        <template #status="{ row }">
          <StatusTag :status="row.status" i18n-prefix="visitor.freight.status" />
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="200" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" :max-inline="4" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 详情抽屉 -->
  <el-drawer v-model="detailVisible" size="var(--bs-layout-drawer-sm)" :title="t('visitor.freight.detail')">
    <el-descriptions v-if="detail" :column="1" border>
      <el-descriptions-item :label="t('visitor.freight.freightNo')">{{ detail.freightNo }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.status')">
        <StatusTag :status="detail.status" i18n-prefix="visitor.freight.status" />
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.shipperCompany')">{{ detail.shipperCompany }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.shipperName')">
        {{ detail.shipperName || '-' }}
        <template v-if="detail.shipperPhone">({{ detail.shipperPhone }})</template>
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.goodsName')">{{ detail.goodsName }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.receiverName')">{{ detail.receiverName || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.plateNo')">{{ detail.plateNo }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.driver')">
        {{ detail.driverName || '-' }}
        <template v-if="detail.driverPhone">({{ detail.driverPhone }})</template>
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.docDeposit')">
        {{ detail.docTypeText || '-' }}
        <template v-if="detail.docNo"> · {{ detail.docNo }}</template>
        <template v-if="detail.docDepositedAt"> · {{ detail.docDepositedAt }}</template>
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.phoneDeposit')">
        {{ detail.phoneDeposited ? detail.phoneDepositedAt : '-' }}
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.escortedAt')">{{ detail.escortedAt || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.freight.leftAt')">{{ detail.leftAt || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('common.form.remark')">{{ detail.remark || '-' }}</el-descriptions-item>
    </el-descriptions>
  </el-drawer>

  <!-- 门岗留存 -->
  <el-dialog v-model="depositVisible" :title="t('visitor.freight.depositAction')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-form v-if="depositRow" label-width="110px">
      <el-form-item :label="t('visitor.freight.docType')">
        <el-select v-model="depositForm.docType" clearable style="width: 100%">
          <el-option :label="t('visitor.freight.docIdcard')" value="idcard" />
          <el-option :label="t('visitor.freight.docDriverLicense')" value="driver_license" />
          <el-option :label="t('visitor.freight.docVehicleLicense')" value="vehicle_license" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('visitor.freight.docNo')">
        <el-input
          v-model="depositForm.docNo"
          :maxlength="64"
          :placeholder="depositRow?.docNo || t('visitor.freight.docNoPlaceholder')"
        />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.docDeposit')">
        <el-switch v-model="depositForm.docDeposited" />
        <span class="freight-hint">{{ t('visitor.freight.docDepositHint') }}</span>
      </el-form-item>
      <el-form-item :label="t('visitor.freight.phoneDeposit')">
        <el-switch v-model="depositForm.phoneDeposited" />
        <span class="freight-hint">{{ t('visitor.freight.phoneDepositHint') }}</span>
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="depositVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="depositSaving" @click="saveDeposit">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <!-- 内网代录 -->
  <el-dialog v-model="createVisible" :title="t('visitor.freight.create')" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form label-width="110px">
      <el-form-item :label="t('visitor.freight.shipperCompany')" required>
        <el-input v-model="createForm.shipperCompany" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.shipperName')">
        <el-input v-model="createForm.shipperName" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.shipperPhone')" required>
        <el-input v-model="createForm.shipperPhone" :maxlength="32" inputmode="tel" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.goodsName')" required>
        <el-input v-model="createForm.goodsName" :maxlength="255" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.receiverName')" required>
        <el-input v-model="createForm.receiverName" :maxlength="64" />
        <div class="freight-hint">{{ t('visitor.freight.receiverHint') }}</div>
      </el-form-item>
      <el-form-item :label="t('visitor.freight.receiverDept')">
        <el-input v-model="createForm.receiverDept" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.plateNo')" required>
        <el-input v-model="createForm.plateNo" :maxlength="32" />
      </el-form-item>
      <el-form-item :label="t('visitor.freight.driver')">
        <el-input v-model="createForm.driverName" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="createForm.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="createVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="createSaving" @click="saveCreate">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.freight-deposit {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1);
}

.freight-hint {
  margin-left: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-muted);
}
</style>
