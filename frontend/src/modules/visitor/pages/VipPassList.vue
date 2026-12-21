<script setup lang="ts">
/**
 * VIP 通行卡（0.86.0）：办公室发放的长期卡 —— 期限可跨月、客户自持；
 * 车辆进员工停车场、人员直接进园区及可进入区域。门岗核验复用 `visitor:visit:checkin`。
 *
 * 列表查看统一（0.73.0）：首列（编号）即入口 → 右侧抽屉；弹窗只留轻量表单/核验。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { pickTitle } from '@/composables/useDangerDelete'
import { useIsMobile } from '@/composables/useIsMobile'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import { useListPage } from '@/composables/useListPage'
import { useDictOptions } from '@/composables/useDict'
import {
  createVipPass,
  deleteVipPass,
  listVisitorZones,
  listVipPasses,
  toggleVipPass,
  updateVipPass,
  verifyVipPass,
  vipPassCounts,
} from '@/api/visitor'
import type { VipPass, VipPassInput, VisitorZone } from '@/api/types'

defineOptions({ name: 'VipPassList' })

const { t } = useI18n()
const isMobileForm = useIsMobile()
const { opts: idTypeOpts } = useDictOptions('visitor_id_type')

const searchModel = ref<Record<string, unknown>>({ q: '' })
const searchFields = computed<SearchField[]>(() => [
  { key: 'q', labelKey: 'visitor.vip.searchName', placeholderKey: 'visitor.vip.placeholderName', width: 260 },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'visitor.vip.countAll', count: 0 },
  { value: 'active', labelKey: 'visitor.vip.statusActive', count: 0 },
  { value: 'expired', labelKey: 'visitor.vip.statusExpired', count: 0 },
  { value: 'suspended', labelKey: 'visitor.vip.statusSuspended', count: 0 },
  { value: 'revoked', labelKey: 'visitor.vip.statusRevoked', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  try {
    counts.value = (await vipPassCounts()) ?? {}
    for (const tab of statusTabs.value) tab.count = counts.value[tab.value] ?? 0
  } catch {
    /* counts optional */
  }
}

const list = useListPage<VipPass>({
  fetch: async (params) => {
    const data = await listVipPasses({ ...params, q: String(searchModel.value.q ?? '') || undefined })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  { prop: 'passNo', labelKey: 'visitor.vip.passNo', width: 175, fixed: 'left', slot: 'passNo' },
  { prop: 'holderName', labelKey: 'visitor.vip.holderName', width: 120 },
  { prop: 'customerName', labelKey: 'visitor.vip.customerName', minWidth: 160 },
  { prop: 'plateNo', labelKey: 'visitor.vip.plateNo', width: 110 },
  { prop: 'cardNo', labelKey: 'visitor.vip.cardNo', width: 130 },
  { prop: 'custodyText', labelKey: 'visitor.vip.custody', width: 100 },
  { prop: 'validFrom', labelKey: 'visitor.vip.validFrom', width: 160 },
  { prop: 'validTo', labelKey: 'visitor.vip.validTo', width: 160 },
  { prop: 'status', labelKey: 'visitor.vip.status', width: 100, slot: 'status' },
]

function rowActions(row: VipPass): ActionItem[] {
  const acts: ActionItem[] = []
  acts.push({ key: 'edit', tip: 'common.action.edit', icon: 'Edit', perm: 'visitor:vip:edit' })
  if (row.rawStatus === 'active') {
    acts.push({ key: 'suspend', tip: 'visitor.vip.suspend', icon: 'TurnOff', perm: 'visitor:vip:edit' })
  }
  if (row.rawStatus === 'suspended') {
    acts.push({ key: 'resume', tip: 'visitor.vip.resume', icon: 'RefreshLeft', perm: 'visitor:vip:edit' })
  }
  if (row.rawStatus !== 'revoked') {
    acts.push({
      key: 'revoke',
      tip: 'visitor.vip.revoke',
      icon: 'CircleClose',
      danger: true,
      perm: 'visitor:vip:edit',
    })
  }
  acts.push({
    key: 'delete',
    tip: 'common.action.delete',
    icon: 'Delete',
    danger: true,
    perm: 'visitor:vip:delete',
    dangerRequest: () => ({
      title: pickTitle(row),
      remove: () => deleteVipPass(row.id),
      onDone: async () => {
        await list.refresh()
      },
    }),
  })
  return acts
}

function onRowAction(key: string, row: VipPass) {
  if (key === 'edit') openEdit(row)
  else if (key === 'suspend') void doToggle(row, 'suspended')
  else if (key === 'resume') void doToggle(row, 'active')
  else if (key === 'revoke') void doRevoke(row)
}

async function doToggle(row: VipPass, status: 'active' | 'suspended') {
  try {
    await toggleVipPass(row.id, status)
    ElMessage.success(t('common.message.saveSuccess'))
    await list.refresh()
  } catch {
    /* http notifies */
  }
}

async function doRevoke(row: VipPass) {
  try {
    await ElMessageBox.confirm(t('visitor.vip.revokeConfirm'), t('visitor.vip.revoke'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await toggleVipPass(row.id, 'revoked')
    ElMessage.success(t('common.message.saveSuccess'))
    await list.refresh()
  } catch {
    /* http notifies */
  }
}

/* ---------------- 详情抽屉（首列入口） ---------------- */

const detailVisible = ref(false)
const detail = ref<VipPass | null>(null)

function openDetail(row: VipPass) {
  detail.value = row
  detailVisible.value = true
}

/* ---------------- 新增 / 编辑 ---------------- */

const dialogVisible = ref(false)
const dialogTitle = ref('')
const editingId = ref<number | null>(null)
const saving = ref(false)
const zones = ref<VisitorZone[]>([])
/** 编辑时已登记证件号的掩码（仅作提示 —— 留空不修改，绝不能拿掩码回写） */
const editMaskedIdNo = ref('')

const form = reactive({
  holderName: '',
  holderPhone: '',
  idType: '',
  idNo: '',
  customerName: '',
  cardNo: '',
  custody: 'self',
  plateNo: '',
  zoneIds: [] as number[],
  validFrom: '',
  validTo: '',
  remark: '',
})

async function loadZones() {
  try {
    const data = await listVisitorZones({ page: 1, size: 200, status: 'enabled' })
    zones.value = data.items ?? []
  } catch {
    zones.value = []
  }
}

function openCreate() {
  editingId.value = null
  editMaskedIdNo.value = ''
  dialogTitle.value = t('visitor.vip.create')
  Object.assign(form, {
    holderName: '',
    holderPhone: '',
    idType: '',
    idNo: '',
    customerName: '',
    cardNo: '',
    custody: 'self',
    plateNo: '',
    zoneIds: [],
    validFrom: '',
    validTo: '',
    remark: '',
  })
  dialogVisible.value = true
  if (!zones.value.length) void loadZones()
}

function openEdit(row: VipPass) {
  editingId.value = row.id
  editMaskedIdNo.value = row.idNo.includes('*') ? row.idNo : ''
  dialogTitle.value = t('visitor.vip.edit')
  Object.assign(form, {
    holderName: row.holderName,
    holderPhone: row.holderPhone,
    idType: row.idType,
    idNo: row.idNo.includes('*') ? '' : row.idNo,
    customerName: row.customerName,
    cardNo: row.cardNo,
    custody: row.custody,
    plateNo: row.plateNo,
    zoneIds: String(row.zoneIds || '')
      .split(',')
      .map((s) => s.trim())
      .filter((s) => /^\d+$/.test(s))
      .map((s) => Number(s)),
    validFrom: row.validFrom,
    validTo: row.validTo,
    remark: row.remark,
  })
  dialogVisible.value = true
  if (!zones.value.length) void loadZones()
}

async function save() {
  saving.value = true
  try {
    const payload: VipPassInput = { ...form, zoneIds: [...form.zoneIds] }
    if (editingId.value) {
      // 编辑时证件号输入框留空 = 保持原值（后端合并语义；本地回显的是掩码，不能回写）
      if (form.idNo.trim()) payload.idNo = form.idNo.trim()
      else delete payload.idNo
    }
    if (editingId.value) await updateVipPass(editingId.value, payload)
    else await createVipPass(payload)
    ElMessage.success(t('common.message.saveSuccess'))
    dialogVisible.value = false
    await list.refresh()
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}

/* ---------------- 门岗核验 ---------------- */

const verifyVisible = ref(false)
const verifyIdentifier = ref('')
const verifyResult = ref<{ pass: boolean; reason: string; holderName?: string; plateNo?: string; zoneNames?: string; validTo?: string } | null>(null)
const verifying = ref(false)

function openVerify() {
  verifyIdentifier.value = ''
  verifyResult.value = null
  verifyVisible.value = true
}

async function submitVerify() {
  if (!verifyIdentifier.value.trim()) {
    ElMessage.warning(t('common.form.required'))
    return
  }
  verifying.value = true
  try {
    verifyResult.value = await verifyVipPass(verifyIdentifier.value.trim())
    await list.refresh()
  } catch {
    /* http notifies */
  } finally {
    verifying.value = false
  }
}

onMounted(() => {
  void loadCounts()
})
</script>

<template>
  <ListPage :title="t('visitor.vip.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'visitor:visit:checkin'" @click="openVerify">
        {{ t('visitor.vip.verify') }}
      </el-button>
      <el-button v-permission="'visitor:vip:create'" type="primary" @click="openCreate">
        {{ t('visitor.vip.create') }}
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
        <template #passNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">{{ row.passNo }}</el-button>
        </template>
        <template #status="{ row }">
          <StatusTag :status="row.status" i18n-prefix="visitor.vip.status" />
        </template>
        <template #extraColumns>
          <el-table-column :label="t('common.action.operate')" width="180" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="rowActions(row)" :max-inline="4" @select="(k: string) => onRowAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <!-- 详情抽屉（列表查看统一：右侧抽屉） -->
  <el-drawer v-model="detailVisible" size="var(--bs-layout-drawer-sm)" :title="t('visitor.vip.detail')">
    <el-descriptions v-if="detail" :column="1" border>
      <el-descriptions-item :label="t('visitor.vip.passNo')">{{ detail.passNo }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.status')">
        <StatusTag :status="detail.status" i18n-prefix="visitor.vip.status" />
      </el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.holderName')">{{ detail.holderName }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.holderPhone')">{{ detail.holderPhone || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.idNo')">{{ detail.idNo || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.customerName')">{{ detail.customerName || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.cardNo')">{{ detail.cardNo || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.custody')">{{ detail.custodyText }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.plateNo')">{{ detail.plateNo || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.zoneIds')">{{ detail.zoneNames || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.validFrom')">{{ detail.validFrom || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.validTo')">{{ detail.validTo || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('visitor.vip.issuedBy')">{{ detail.issuedByName || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="t('common.form.remark')">{{ detail.remark || '-' }}</el-descriptions-item>
    </el-descriptions>
  </el-drawer>

  <!-- 新增 / 编辑（轻量表单弹窗） -->
  <el-dialog v-model="dialogVisible" :title="dialogTitle" width="var(--bs-layout-dialog-md)" append-to-body>
    <el-form :label-position="isMobileForm ? 'top' : 'right'" label-width="110px">
      <el-form-item :label="t('visitor.vip.holderName')" required>
        <el-input v-model="form.holderName" :maxlength="64" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.holderPhone')">
        <el-input v-model="form.holderPhone" :maxlength="32" inputmode="tel" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.idType')">
        <el-select v-model="form.idType" clearable style="width: 100%">
          <el-option v-for="opt in idTypeOpts" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('visitor.vip.idNo')">
        <el-input v-model="form.idNo" :maxlength="64" />
        <div v-if="editMaskedIdNo" class="vip-hint">{{ t('visitor.vip.idNoKeepHint') }}</div>
      </el-form-item>
      <el-form-item :label="t('visitor.vip.customerName')">
        <el-input v-model="form.customerName" :maxlength="128" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.cardNo')">
        <el-input v-model="form.cardNo" :maxlength="32" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.custody')">
        <el-radio-group v-model="form.custody">
          <el-radio value="self">{{ t('visitor.vip.custodySelf') }}</el-radio>
          <el-radio value="guard">{{ t('visitor.vip.custodyGuard') }}</el-radio>
        </el-radio-group>
      </el-form-item>
      <el-form-item :label="t('visitor.vip.plateNo')">
        <el-input v-model="form.plateNo" :maxlength="32" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.zoneIds')">
        <el-select v-model="form.zoneIds" multiple filterable style="width: 100%">
          <el-option v-for="z in zones" :key="z.id" :label="z.name" :value="z.id" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('visitor.vip.validFrom')">
        <el-date-picker v-model="form.validFrom" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t('visitor.vip.validTo')">
        <el-date-picker v-model="form.validTo" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" />
      </el-form-item>
      <el-form-item :label="t('common.form.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="dialogVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-dialog>

  <!-- 门岗核验（轻量弹窗） -->
  <el-dialog v-model="verifyVisible" :title="t('visitor.vip.verify')" width="var(--bs-layout-dialog-sm)" append-to-body>
    <el-input
      v-model="verifyIdentifier"
      :placeholder="t('visitor.vip.verifyPlaceholder')"
      clearable
      @keyup.enter="submitVerify"
    />
    <div v-if="verifyResult" class="vip-verify-result">
      <el-alert
        :title="verifyResult.pass ? t('visitor.vip.verifyPass') : t('visitor.vip.verifyDeny')"
        :type="verifyResult.pass ? 'success' : 'error'"
        :closable="false"
        show-icon
      >
        <template v-if="verifyResult.pass">
          <div v-if="verifyResult.holderName">{{ t('visitor.vip.holderName') }}: {{ verifyResult.holderName }}</div>
          <div v-if="verifyResult.plateNo">{{ t('visitor.vip.plateNo') }}: {{ verifyResult.plateNo }}</div>
          <div v-if="verifyResult.zoneNames">{{ t('visitor.vip.zoneIds') }}: {{ verifyResult.zoneNames }}</div>
          <div v-if="verifyResult.validTo">{{ t('visitor.vip.validTo') }}: {{ verifyResult.validTo }}</div>
        </template>
        <template v-else>{{ verifyResult.reason }}</template>
      </el-alert>
    </div>
    <template #footer>
      <el-button @click="verifyVisible = false">{{ t('common.action.close') }}</el-button>
      <el-button type="primary" :loading="verifying" @click="submitVerify">{{ t('visitor.vip.verify') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.vip-verify-result {
  margin-top: var(--bs-space-3);
}

.vip-hint {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
