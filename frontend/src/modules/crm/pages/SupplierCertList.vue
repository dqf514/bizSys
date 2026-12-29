<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { useDictOptions } from '@/composables/useDict'
import {
  changeSupplierStatus,
  createSupplierCert,
  downloadSupplierCertAttachment,
  getSupplierSnapshot,
  listSupplierCertAttachments,
  listSupplierCerts,
  listSupplierOverview,
  listSupplierScorecards,
  listSupplierSnapshots,
  publishSupplierSnapshot,
  scanSupplierCerts,
  upsertSupplierScorecard,
  uploadSupplierCertFile,
  verifySupplierCert,
  type SupplierOverviewRow,
} from '@/api/supplier'

defineOptions({ name: 'SupplierCertList' })

const { t } = useI18n()
const NS = 'crm.supplierMgmt.cert'
const { opts: certTypeOpts } = useDictOptions('supplier_cert_type')
const { opts: lifecycleOpts } = useDictOptions('supplier_lifecycle')

const activeTab = ref('overview')

/* ---------- 13 态总览 ---------- */
const overviewRows = ref<SupplierOverviewRow[]>([])
const overviewLoading = ref(false)
const overviewQuery = reactive({ q: '', lifecycleState: '', page: 1, size: 20 })
const overviewTotal = ref(0)
const lifecycleCounts = ref<Record<string, number>>({})

async function loadOverview() {
  overviewLoading.value = true
  try {
    const d = await listSupplierOverview({ ...overviewQuery })
    overviewRows.value = d.items
    overviewTotal.value = d.total
    lifecycleCounts.value = d.lifecycleCounts || {}
  } catch {
    overviewRows.value = []
  } finally {
    overviewLoading.value = false
  }
}

function lifecycleLabel(code: string): string {
  const found = lifecycleOpts.value.find((o) => o.value === code)
  return found ? found.label : code
}

const overviewColumns: ListColumn[] = [
  { prop: 'name', labelKey: `${NS}.name`, minWidth: 200, slot: 'name' },
  { prop: 'customerNo', labelKey: `${NS}.customerNo`, width: 130 },
  { prop: 'lifecycleState', labelKey: `${NS}.lifecycle`, width: 170, slot: 'lifecycleState' },
  { prop: 'admitStatus', labelKey: `${NS}.admitStatus`, width: 110 },
  { prop: 'cooperationStatus', labelKey: `${NS}.coopStatus`, width: 120 },
  { prop: 'supplyCategory', labelKey: `${NS}.supplyCategory`, minWidth: 160, showOverflowTooltip: true },
]

async function changeStatusPrompt(row: SupplierOverviewRow, action: string) {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.statusReasonPrompt`), t(`${NS}.changeStatus`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.statusReasonRequired`)),
    })
    await changeSupplierStatus(row.id, action, value.trim())
    ElMessage.success(t('common.message.operationSuccess'))
    await loadOverview()
  } catch {
    /* cancelled or http error */
  }
}

/* ---------- 证照管理 ---------- */
const certRows = ref<Record<string, unknown>[]>([])
const certTotal = ref(0)
const certLoading = ref(false)
const certQuery = reactive({ q: '', page: 1, size: 20 })

async function loadCerts() {
  certLoading.value = true
  try {
    const d = await listSupplierCerts({ ...certQuery })
    certRows.value = d.items
    certTotal.value = d.total
  } catch {
    certRows.value = []
  } finally {
    certLoading.value = false
  }
}

const certColumns: ListColumn[] = [
  { prop: 'certNo', labelKey: `${NS}.certNo`, minWidth: 150, slot: 'certNo' },
  { prop: 'certType', labelKey: `${NS}.certType`, width: 120 },
  { prop: 'validTo', labelKey: `${NS}.validTo`, width: 130 },
  { prop: 'statusHint', labelKey: 'common.form.status', width: 120, slot: 'statusHint' },
  { prop: 'attachmentCount', labelKey: `${NS}.attachments`, width: 90 },
  { prop: 'issuingBody', labelKey: `${NS}.issuingBody`, minWidth: 150, showOverflowTooltip: true },
]

const certDlg = reactive({ visible: false, saving: false })
const certForm = reactive({
  customerId: undefined as number | undefined,
  certType: 'iso9001',
  certNo: '',
  issuingBody: '',
  validFrom: '',
  validTo: '',
  scopeText: '',
})

const allSuppliers = ref<{ label: string; value: number }[]>([])
async function loadAllSuppliers() {
  try {
    const d = await listSupplierOverview({ page: 1, size: 100 })
    allSuppliers.value = d.items.map((s) => ({ label: `${s.name} (${s.customerNo})`, value: s.id }))
  } catch {
    allSuppliers.value = []
  }
}

async function openCreateCert() {
  certForm.customerId = undefined
  certForm.certType = 'iso9001'
  certForm.certNo = ''
  certForm.issuingBody = ''
  certForm.validFrom = ''
  certForm.validTo = ''
  certForm.scopeText = ''
  await loadAllSuppliers()
  certDlg.visible = true
}

async function submitCert() {
  if (!certForm.customerId || !certForm.certNo.trim()) {
    ElMessage.warning(t(`${NS}.certRequiredTip`))
    return
  }
  certDlg.saving = true
  try {
    await createSupplierCert({ ...certForm })
    ElMessage.success(t('common.message.createSuccess'))
    certDlg.visible = false
    await loadCerts()
  } catch {
    /* http notified */
  } finally {
    certDlg.saving = false
  }
}

/* 证照详情抽屉：上传、附件下载、人工验真 */
const certDrawer = reactive({ visible: false, row: {} as Record<string, unknown> })
const certFiles = ref<{ id: number; name: string; size: number }[]>([])
const fileInputRef = ref<HTMLInputElement | null>(null)
const verifyForm = reactive({ verifyResult: 'pass', verifyUrl: '', verifyNote: '' })

async function openCertDrawer(row: Record<string, unknown>) {
  certDrawer.row = row
  verifyForm.verifyResult = 'pass'
  verifyForm.verifyUrl = String(row.verifyUrl || '')
  verifyForm.verifyNote = ''
  certDrawer.visible = true
  await loadCertFiles(Number(row.id))
}

async function loadCertFiles(cid: number) {
  try {
    const d = await listSupplierCertAttachments(cid)
    certFiles.value = d.items
  } catch {
    certFiles.value = []
  }
}

function pickCertFile() {
  fileInputRef.value?.click()
}

async function onCertFileChange(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  if (!f) return
  try {
    await uploadSupplierCertFile(Number(certDrawer.row.id), f)
    ElMessage.success(t('common.message.operationSuccess'))
    await loadCertFiles(Number(certDrawer.row.id))
    await loadCerts()
  } catch {
    /* http notified */
  } finally {
    input.value = ''
  }
}

async function submitVerify() {
  try {
    await verifySupplierCert(Number(certDrawer.row.id), {
      verifyResult: verifyForm.verifyResult,
      verifyUrl: verifyForm.verifyUrl,
      verifyNote: verifyForm.verifyNote,
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadCerts()
  } catch {
    /* http notified */
  }
}

async function doScanCerts() {
  try {
    const res = await scanSupplierCerts()
    ElMessage.success(t(`${NS}.scanDone`, { due: res.due, expired: res.expired }))
  } catch {
    /* http notified */
  }
}

/* ---------- 名录快照 ---------- */
const snaps = ref<Record<string, unknown>[]>([])
const snapsTotal = ref(0)
const snapsQuery = reactive({ page: 1, size: 20 })

async function loadSnaps() {
  try {
    const d = await listSupplierSnapshots({ ...snapsQuery })
    snaps.value = d.items
    snapsTotal.value = d.total
  } catch {
    snaps.value = []
  }
}

const snapColumns: ListColumn[] = [
  { prop: 'versionNo', labelKey: `${NS}.versionNo`, width: 100, slot: 'versionNo' },
  { prop: 'publishedAt', labelKey: `${NS}.publishedAt`, width: 170 },
  { prop: 'publishedBy', labelKey: `${NS}.publishedBy`, width: 130 },
  { prop: 'itemCount', labelKey: `${NS}.itemCount`, width: 100 },
  { prop: 'signatureValid', labelKey: `${NS}.signatureValid`, width: 120, slot: 'signatureValid' },
  { prop: 'status', labelKey: 'common.form.status', width: 110 },
  { prop: 'publishReason', labelKey: `${NS}.publishReason`, minWidth: 220, showOverflowTooltip: true },
]

async function publishSnap() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.publishReasonPrompt`), t(`${NS}.publishSnapshot`), {
      inputValue: t(`${NS}.manualPublish`),
    })
    await publishSupplierSnapshot(value || '')
    ElMessage.success(t('common.message.operationSuccess'))
    await loadSnaps()
  } catch {
    /* cancelled */
  }
}

const snapDetailDlg = reactive({ visible: false, data: {} as Record<string, unknown>, items: [] as Record<string, unknown>[] })
async function viewSnap(row: Record<string, unknown>) {
  try {
    const d = await getSupplierSnapshot(Number(row.id))
    snapDetailDlg.data = d
    snapDetailDlg.items = (d.items || []) as Record<string, unknown>[]
    snapDetailDlg.visible = true
  } catch {
    /* http notified */
  }
}

/* ---------- 绩效卡 ---------- */
const cards = ref<Record<string, unknown>[]>([])
const cardsTotal = ref(0)
const cardDlg = reactive({ visible: false, saving: false })
const cardForm = reactive({
  customerId: undefined as number | undefined,
  period: new Date().toISOString().slice(0, 7),
  qualityScore: undefined as number | undefined,
  deliveryScore: undefined as number | undefined,
  serviceScore: undefined as number | undefined,
  remark: '',
})

async function loadCards() {
  try {
    const d = await listSupplierScorecards({ page: 1, size: 50 })
    cards.value = d.items
    cardsTotal.value = d.total
  } catch {
    cards.value = []
  }
}

async function openCardDlg() {
  await loadAllSuppliers()
  cardDlg.visible = true
}

async function submitCard() {
  if (!cardForm.customerId || !cardForm.period) {
    ElMessage.warning(t(`${NS}.cardRequiredTip`))
    return
  }
  cardDlg.saving = true
  try {
    await upsertSupplierScorecard({ ...cardForm })
    ElMessage.success(t('common.message.operationSuccess'))
    cardDlg.visible = false
    await loadCards()
  } catch {
    /* http notified */
  } finally {
    cardDlg.saving = false
  }
}

const cardColumns: ListColumn[] = [
  { prop: 'supplierName', labelKey: `${NS}.name`, minWidth: 180 },
  { prop: 'period', labelKey: `${NS}.period`, width: 100 },
  { prop: 'iqcPassRate', labelKey: `${NS}.iqcRate`, width: 120 },
  { prop: 'onTimeRate', labelKey: `${NS}.onTimeRate`, width: 120 },
  { prop: 'overdueCount', labelKey: `${NS}.overdueCount`, width: 110 },
  { prop: 'totalScore', labelKey: `${NS}.totalScore`, width: 100 },
  { prop: 'grade', labelKey: `${NS}.grade`, width: 90, slot: 'grade' },
]

onMounted(() => {
  void loadOverview()
  void loadCerts()
  void loadSnaps()
  void loadCards()
})

const computedLifecycleFilterOpts = computed(() => lifecycleOpts.value)
</script>

<template>
  <div class="bs-page bs-page--scroll supplier-cert-page">
    <PageHeader :title="t(`${NS}.title`)" />

    <div class="bs-page-card">
      <el-tabs v-model="activeTab">
        <!-- 13 态总览 -->
        <el-tab-pane :label="t(`${NS}.tabOverview`)" name="overview">
          <div class="filter-bar">
            <el-input v-model="overviewQuery.q" :placeholder="t(`${NS}.searchPlaceholder`)" clearable style="width: 240px" @keyup.enter="overviewQuery.page = 1; loadOverview()" />
            <el-select v-model="overviewQuery.lifecycleState" clearable :placeholder="t(`${NS}.lifecycle`)" style="width: 210px" @change="overviewQuery.page = 1; loadOverview()">
              <el-option v-for="o in computedLifecycleFilterOpts" :key="o.value" :label="`${o.label} (${lifecycleCounts[o.value] || 0})`" :value="o.value" />
            </el-select>
            <el-button type="primary" @click="overviewQuery.page = 1; loadOverview()">{{ t('common.action.search') }}</el-button>
          </div>
          <ListTable :columns="overviewColumns" :data="overviewRows" :loading="overviewLoading" :total="overviewTotal" :page="overviewQuery.page" :size="overviewQuery.size" row-key="id" @update:page="(p: number) => { overviewQuery.page = p; loadOverview() }">
            <template #name="{ row }">{{ row.name }}</template>
            <template #lifecycleState="{ row }">
              <el-tag size="small" :type="row.lifecycleState === 'QUALIFIED' ? 'success' : row.lifecycleState === 'ELIMINATED' || row.lifecycleState === 'FROZEN' ? 'danger' : 'info'">
                {{ lifecycleLabel(String(row.lifecycleState)) }}
              </el-tag>
            </template>
            <template #extraColumns>
              <el-table-column :label="t('common.action.operate')" width="250" fixed="right">
                <template #default="{ row }">
                  <el-button v-permission="'crm:supplierCert:status'" link type="warning" size="small" @click="changeStatusPrompt(row, 'suspend')">
                    {{ t(`${NS}.actSuspend`) }}
                  </el-button>
                  <el-button v-permission="'crm:supplierCert:status'" link type="success" size="small" @click="changeStatusPrompt(row, 'resume')">
                    {{ t(`${NS}.actResume`) }}
                  </el-button>
                  <el-button v-permission="'crm:supplierCert:status'" link type="danger" size="small" @click="changeStatusPrompt(row, 'freeze')">
                    {{ t(`${NS}.actFreeze`) }}
                  </el-button>
                  <el-button v-permission="'crm:supplierCert:status'" link type="info" size="small" @click="changeStatusPrompt(row, 'eliminate')">
                    {{ t(`${NS}.actEliminate`) }}
                  </el-button>
                </template>
              </el-table-column>
            </template>
          </ListTable>
        </el-tab-pane>

        <!-- 证照管理 -->
        <el-tab-pane :label="t(`${NS}.tabCerts`)" name="certs">
          <div class="filter-bar">
            <el-input v-model="certQuery.q" :placeholder="t(`${NS}.certSearchPlaceholder`)" clearable style="width: 240px" @keyup.enter="loadCerts" />
            <el-button @click="loadCerts">{{ t('common.action.search') }}</el-button>
            <el-button v-permission="'crm:supplierCert:edit'" plain size="small" @click="doScanCerts">{{ t(`${NS}.scanDue`) }}</el-button>
            <el-button v-permission="'crm:supplierCert:create'" type="primary" @click="openCreateCert">{{ t(`${NS}.createCert`) }}</el-button>
          </div>
          <ListTable :columns="certColumns" :data="certRows" :loading="certLoading" :total="certTotal" :page="certQuery.page" :size="certQuery.size" row-key="id" @update:page="(p: number) => { certQuery.page = p; loadCerts() }">
            <template #certNo="{ row }">
              <el-button link type="primary" @click="openCertDrawer(row)">{{ row.certNo }}</el-button>
            </template>
            <template #statusHint="{ row }">
              <el-tag size="small" :type="row.statusHint === 'expired' ? 'danger' : row.statusHint === 'suspended' ? 'warning' : 'success'">
                {{ t(`${NS}.statusMap.${row.statusHint}`) }}
              </el-tag>
            </template>
            <template #extraColumns>
              <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="openCertDrawer(row)">{{ t(`${NS}.manage`) }}</el-button>
                </template>
              </el-table-column>
            </template>
          </ListTable>
        </el-tab-pane>

        <!-- 名录快照 -->
        <el-tab-pane :label="t(`${NS}.tabSnapshots`)" name="snapshots">
          <div class="filter-bar">
            <el-button v-permission="'crm:supplierCert:snapshot'" type="primary" @click="publishSnap">{{ t(`${NS}.publishSnapshot`) }}</el-button>
          </div>
          <ListTable :columns="snapColumns" :data="snaps" :total="snapsTotal" :page="snapsQuery.page" :size="snapsQuery.size" row-key="id" @update:page="(p: number) => { snapsQuery.page = p; loadSnaps() }">
            <template #versionNo="{ row }">
              <el-button link type="primary" @click="viewSnap(row)">V{{ row.versionNo }}</el-button>
            </template>
            <template #signatureValid="{ row }">
              <el-tag size="small" :type="row.signatureValid ? 'success' : 'danger'">
                {{ row.signatureValid ? t(`${NS}.sigValid`) : t(`${NS}.sigInvalid`) }}
              </el-tag>
            </template>
          </ListTable>
        </el-tab-pane>

        <!-- 绩效卡 -->
        <el-tab-pane :label="t(`${NS}.tabScorecards`)" name="scorecards">
          <div class="filter-bar">
            <el-button v-permission="'crm:supplierCert:scorecard'" type="primary" @click="openCardDlg">{{ t(`${NS}.calcCard`) }}</el-button>
          </div>
          <ListTable :columns="cardColumns" :data="cards" :total="cardsTotal" :page="1" :size="50" :show-pagination="false" row-key="id">
            <template #grade="{ row }">
              <el-tag size="small" :type="row.light === 'green' ? 'success' : row.light === 'yellow' ? 'warning' : 'danger'">
                {{ row.grade }} ({{ row.light }})
              </el-tag>
            </template>
          </ListTable>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 新建证照 -->
    <el-dialog v-model="certDlg.visible" :title="t(`${NS}.createCert`)" width="var(--bs-layout-dialog-md)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.name`)" required>
          <el-select v-model="certForm.customerId" filterable style="width: 100%">
            <el-option v-for="o in allSuppliers" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.certType`)" required>
          <el-select v-model="certForm.certType" style="width: 100%">
            <el-option v-for="o in certTypeOpts" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.certNo`)" required>
          <el-input v-model="certForm.certNo" maxlength="64" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.issuingBody`)">
          <el-input v-model="certForm.issuingBody" maxlength="120" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="t(`${NS}.validFrom`)">
              <el-date-picker v-model="certForm.validFrom" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="t(`${NS}.validTo`)">
              <el-date-picker v-model="certForm.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="t(`${NS}.scopeText`)">
          <el-input v-model="certForm.scopeText" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="certDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="certDlg.saving" @click="submitCert">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 证照详情抽屉 -->
    <el-drawer v-model="certDrawer.visible" :title="String(certDrawer.row.certNo || '')" size="var(--bs-layout-drawer-md)">
      <el-descriptions :column="1" border size="small">
        <el-descriptions-item :label="t(`${NS}.validTo`)">{{ certDrawer.row.validTo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t(`${NS}.scopeText`)">{{ certDrawer.row.scopeText || '-' }}</el-descriptions-item>
      </el-descriptions>

      <div class="section-title">{{ t(`${NS}.attachments`) }}</div>
      <input ref="fileInputRef" type="file" style="display: none" @change="onCertFileChange" />
      <el-button v-permission="'crm:supplierCert:edit'" size="small" type="primary" plain @click="pickCertFile">
        {{ t(`${NS}.uploadFile`) }}
      </el-button>
      <div class="file-list">
        <div v-for="f in certFiles" :key="f.id" class="file-item">
          <span>{{ f.name }}</span>
          <el-button link type="primary" size="small" @click="downloadSupplierCertAttachment(Number(certDrawer.row.id), f.id, f.name)">
            {{ t('common.action.download') }}
          </el-button>
        </div>
      </div>

      <div class="section-title">{{ t(`${NS}.manualVerify`) }}</div>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.verifyResult`)">
          <el-select v-model="verifyForm.verifyResult" style="width: 100%">
            <el-option label="pass" value="pass" />
            <el-option label="fail" value="fail" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.verifyUrl`)">
          <el-input v-model="verifyForm.verifyUrl" maxlength="255" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.verifyNote`)" required>
          <el-input v-model="verifyForm.verifyNote" type="textarea" :rows="2" />
        </el-form-item>
        <el-button v-permission="'crm:supplierCert:edit'" type="primary" size="small" @click="submitVerify">
          {{ t(`${NS}.saveVerify`) }}
        </el-button>
      </el-form>
    </el-drawer>

    <!-- 历史名录快照查看 -->
    <el-dialog v-model="snapDetailDlg.visible" :title="`V${snapDetailDlg.data.versionNo || ''}`" width="var(--bs-layout-dialog-lg)" append-to-body>
      <el-alert
        :title="snapDetailDlg.data.signatureValid ? t(`${NS}.sigValid`) : t(`${NS}.sigInvalid`)"
        :type="snapDetailDlg.data.signatureValid ? 'success' : 'error'"
        :closable="false"
        class="sig-alert"
      />
      <el-table :data="snapDetailDlg.items" border size="small" max-height="440">
        <el-table-column prop="customerNo" :label="t(`${NS}.customerNo`)" width="130" />
        <el-table-column prop="name" :label="t(`${NS}.name`)" min-width="200" />
        <el-table-column prop="admitStatus" :label="t(`${NS}.admitStatus`)" width="110" />
        <el-table-column prop="supplyCategory" :label="t(`${NS}.supplyCategory`)" min-width="160" />
      </el-table>
    </el-dialog>

    <!-- 绩效卡弹窗 -->
    <el-dialog v-model="cardDlg.visible" :title="t(`${NS}.calcCard`)" width="var(--bs-layout-dialog-md)" append-to-body>
      <el-alert :title="t(`${NS}.cardTip`)" type="info" :closable="false" class="sig-alert" />
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.name`)" required>
          <el-select v-model="cardForm.customerId" filterable style="width: 100%">
            <el-option v-for="o in allSuppliers" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.period`)" required>
          <el-input v-model="cardForm.period" placeholder="2026-12" maxlength="16" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.qualityScoreManual`)">
          <el-input-number v-model="cardForm.qualityScore" :min="0" :max="100" controls-position="right" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.deliveryScoreManual`)">
          <el-input-number v-model="cardForm.deliveryScore" :min="0" :max="100" controls-position="right" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.serviceScoreManual`)">
          <el-input-number v-model="cardForm.serviceScore" :min="0" :max="100" controls-position="right" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="cardDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="cardDlg.saving" @click="submitCard">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.filter-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
  flex-wrap: wrap;
}

.section-title {
  margin: var(--bs-space-4) 0 var(--bs-space-2);
  font-weight: 600;
}

.file-list {
  margin-top: var(--bs-space-2);
}

.file-item {
  display: flex;
  justify-content: space-between;
  align-items: center;
  padding: var(--bs-space-2) 0;
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.sig-alert {
  margin-bottom: var(--bs-space-3);
}
</style>
