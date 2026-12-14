<script setup lang="ts">
/**
 * 资源扫码盘点（0.48.0）。
 *
 * - 盘点单走 Ledger 九件套（建单即按范围快照明细，范围建后不可改）；
 * - 「明细 / 扫码」在抽屉里：只有「盘点中」可以扫码，扫到的码走统一解析口径
 *   （统一码 / 旧码 / 别名都认），重复扫幂等、范围外记 extra。
 */
import { reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import type { ActionItem } from '@/components/list/ActionBar.vue'
import { listResourceCheckItems, resourceCheckApi, scanResourceCheckItem } from '@/api/resource'
import type { LedgerRow, ResourceCheckItemRow, ResourceCheckSummary } from '@/api/types'

defineOptions({ name: 'ResourceCheckList' })

const NS = 'asset.resourceCheck'
const { t } = useI18n()

const drawer = reactive({
  visible: false,
  loading: false,
  id: 0,
  checkNo: '',
  status: '',
  result: '',
  q: '',
  items: [] as ResourceCheckItemRow[],
  summary: null as ResourceCheckSummary | null,
})

const scan = reactive({ code: '', saving: false })

function extraRowActions(_row: LedgerRow): ActionItem[] {
  return [{ key: 'items', tip: `${NS}.action.items`, icon: 'List', perm: 'asset:resourceCheck:list' }]
}

async function loadItems() {
  drawer.loading = true
  try {
    const data = await listResourceCheckItems(drawer.id, { result: drawer.result, q: drawer.q })
    drawer.items = data.items ?? []
    drawer.summary = data.summary ?? null
  } finally {
    drawer.loading = false
  }
}

async function openItems(row: LedgerRow) {
  drawer.id = Number(row.id)
  drawer.checkNo = String(row.checkNo ?? '')
  drawer.status = String(row.status ?? '')
  drawer.result = ''
  drawer.q = ''
  drawer.visible = true
  await loadItems()
}

async function onExtraAction(key: string, row: LedgerRow) {
  if (key === 'items') await openItems(row)
}

async function submitScan() {
  const code = scan.code.trim()
  if (!code) {
    ElMessage.warning(t(`${NS}.scanEmpty`))
    return
  }
  scan.saving = true
  try {
    const res = await scanResourceCheckItem(drawer.id, code)
    if (res.duplicate) {
      ElMessage.warning(t(`${NS}.scanDuplicate`))
    } else {
      ElMessage.success(t(`${NS}.scanDone`, { name: res.item.resourceName || res.item.resourceCode }))
    }
    scan.code = ''
    await loadItems()
  } catch {
    /* http 已提示（例如单据不在盘点中 / 编码解析不到资源） */
  } finally {
    scan.saving = false
  }
}

function resultTagType(result: string): 'success' | 'danger' | 'warning' | 'info' {
  if (result === 'found') return 'success'
  if (result === 'missing') return 'danger'
  if (result === 'extra') return 'warning'
  return 'info'
}
</script>

<template>
  <LedgerPage
    :ns="NS"
    :api="resourceCheckApi"
    perm-prefix="asset:resourceCheck"
    :columns="[
      { prop: 'checkNo', minWidth: 150, showOverflowTooltip: true },
      { prop: 'name', minWidth: 180, showOverflowTooltip: true },
      { prop: 'scopeType', width: 120 },
      { prop: 'scopeValue', minWidth: 140, showOverflowTooltip: true },
      { prop: 'planDate', width: 115 },
      { prop: 'totalLines', width: 80 },
      { prop: 'foundLines', width: 90 },
      { prop: 'missingLines', width: 90 },
      { prop: 'extraLines', width: 90 },
      { prop: 'ownerName', width: 110 },
      { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160 },
    ]"
    doc-no-prop="checkNo"
    :system-fields="['check_no']"
    :locked-states="['counting', 'done']"
    :extra-row-actions="extraRowActions"
    :extra-action-handler="onExtraAction"
  />

  <el-drawer v-model="drawer.visible" :title="drawer.checkNo || t(`${NS}.items`)" size="var(--bs-layout-drawer-lg)">
    <div v-loading="drawer.loading" class="rc-body">
      <el-alert :title="t(`${NS}.tip`)" type="info" :closable="false" class="rc-tip" />

      <div v-if="drawer.summary" class="rc-summary">
        {{
          t(`${NS}.summary`, {
            total: drawer.summary.total,
            found: drawer.summary.found,
            missing: drawer.summary.missing,
            extra: drawer.summary.extra,
            pending: drawer.summary.pending,
          })
        }}
      </div>

      <div v-if="drawer.status === 'counting'" class="rc-scan">
        <el-input
          v-model="scan.code"
          :placeholder="t(`${NS}.scanPlaceholder`)"
          clearable
          @keyup.enter="submitScan"
        />
        <el-button type="primary" :loading="scan.saving" @click="submitScan">{{ t(`${NS}.scan`) }}</el-button>
      </div>

      <div class="rc-filter">
        <el-select v-model="drawer.result" clearable style="width: 140px" @change="loadItems">
          <el-option v-for="r in ['pending', 'found', 'missing', 'extra']" :key="r" :label="t(`${NS}.result.${r}`)" :value="r" />
        </el-select>
        <el-input
          v-model="drawer.q"
          clearable
          style="width: 220px"
          :placeholder="t(`${NS}.searchPlaceholder`)"
          @keyup.enter="loadItems"
          @clear="loadItems"
        />
        <el-button @click="loadItems">{{ t('common.action.search') }}</el-button>
      </div>

      <el-table :data="drawer.items" size="small" border>
        <el-table-column prop="lineNo" :label="t(`${NS}.field.line_no`)" width="70" />
        <el-table-column prop="resourceCode" :label="t(`${NS}.field.resource_code`)" min-width="170" show-overflow-tooltip />
        <el-table-column prop="resourceName" :label="t(`${NS}.field.resource_name`)" min-width="150" show-overflow-tooltip />
        <el-table-column prop="deptName" :label="t(`${NS}.field.dept_name`)" min-width="120" show-overflow-tooltip />
        <el-table-column prop="location" :label="t(`${NS}.field.location`)" min-width="120" show-overflow-tooltip />
        <el-table-column :label="t(`${NS}.field.result`)" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="resultTagType(row.result)">{{ t(`${NS}.result.${row.result}`) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="scannedAt" :label="t(`${NS}.field.scanned_at`)" width="160" />
        <el-table-column prop="scannedBy" :label="t(`${NS}.field.scanned_by`)" width="110" />
      </el-table>
    </div>
  </el-drawer>
</template>

<style scoped>
.rc-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.rc-tip {
  flex: none;
}

.rc-summary {
  font-weight: 600;
}

.rc-scan {
  display: flex;
  gap: 8px;
}

.rc-filter {
  display: flex;
  gap: 8px;
  flex-wrap: wrap;
}
</style>
