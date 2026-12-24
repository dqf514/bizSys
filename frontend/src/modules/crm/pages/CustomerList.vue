<script setup lang="ts">
import { computed, nextTick, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox, type FormInstance, type UploadFile } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ExportButton from '@/components/list/ExportButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import SmartInput from '@/components/form/SmartInput.vue'
import CustomerDetailDrawer from '../components/CustomerDetailDrawer.vue'
import { useListPage } from '@/composables/useListPage'
import { confirmDiscard, useDirtyGuard } from '@/composables/useDirtyGuard'
import { useDictOptions } from '@/composables/useDict'
import { recordSmartHistory } from '@/composables/smartInputHistory'
import {
  listCustomers,
  customerCounts,
  createCustomer,
  updateCustomer,
  deleteCustomer,
  exportCustomers,
  downloadCustomerTemplate,
  importCustomers,
} from '@/api/crm'
import type { Customer } from '@/api/types'

defineOptions({ name: 'CustomerList' })

const { t } = useI18n()

/* ---------- 页面级视图：往来单位（门户账号已并入「门户账号」页 /crm/accounts） ---------- */
const route = useRoute()
const router = useRouter()

const searchModel = ref<Record<string, any>>({ q: '', taxNo: '', partnerType: '' })
const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'crm.customer.searchName',
    placeholderKey: 'crm.customer.placeholderName',
    width: 220,
  },
  {
    key: 'taxNo',
    labelKey: 'crm.customer.searchTaxNo',
    placeholderKey: 'crm.customer.placeholderTaxNo',
    width: 200,
  },
  {
    key: 'partnerType',
    labelKey: 'crm.customer.partnerType',
    type: 'select',
    width: 150,
    options: [
      { label: t('crm.customer.partnerTypeCustomer'), value: 'customer' },
      { label: t('crm.customer.partnerTypeSupplier'), value: 'supplier' },
      { label: t('crm.customer.partnerTypeBoth'), value: 'both' },
    ],
  },
])

function onReset() {
  searchModel.value = { q: '', taxNo: '', partnerType: '' }
  list.reset()
}

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'enabled', labelKey: 'crm.customer.enabled', count: 0 },
  { value: 'disabled', labelKey: 'crm.customer.disabled', count: 0 },
])

const counts = ref<Record<string, number>>({})

async function loadCounts() {
  // 「全部」以后端下发的 `all` 为准（见 useListPage::loadCounts）
  const data = await list.loadCounts(customerCounts, statusTabs.value)
  counts.value = data
}

onMounted(() => void loadCounts())

const list = useListPage<Customer>({
  fetch: async (params) => {
    const data = await listCustomers({
      ...params,
      q: searchModel.value.q || undefined,
      filters: {
        taxNo: searchModel.value.taxNo || undefined,
        partner_type: searchModel.value.partnerType || undefined,
      },
    })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  exportFn: (params) =>
    exportCustomers({
      ...params,
      q: searchModel.value.q || undefined,
      filters: {
        taxNo: searchModel.value.taxNo || undefined,
        partner_type: searchModel.value.partnerType || undefined,
      },
    }),
  defaultStatus: 'enabled',
  onLoaded: () => {
    void loadCounts()
  },
})

const columns: ListColumn[] = [
  {
    prop: 'customerNo',
    labelKey: 'crm.customer.customerNo',
    width: 130,
    fixed: 'left',
    sortable: 'customer_no',
  },
  { prop: 'name', labelKey: 'crm.customer.name', minWidth: 180, fixed: 'left', sortable: 'name' },
  {
    prop: 'partnerType',
    labelKey: 'crm.customer.partnerType',
    width: 110,
    sortable: 'partner_type',
  },
  {
    prop: 'customerType',
    labelKey: 'crm.customer.customerType',
    width: 110,
    sortable: 'customer_type',
  },
  { prop: 'contactPerson', labelKey: 'crm.customer.contactPerson', width: 110 },
  { prop: 'taxNo', labelKey: 'crm.customer.taxNo', width: 170 },
  { prop: 'grade', labelKey: 'crm.customer.grade', width: 80, sortable: 'grade' },
  { prop: 'status', labelKey: 'crm.customer.status', width: 90, sortable: 'status' },
  { prop: 'province', labelKey: 'crm.customer.province', width: 100 },
  { prop: 'city', labelKey: 'crm.customer.city', width: 100 },
  { prop: 'payOrg', labelKey: 'crm.customer.payOrg', minWidth: 140 },
  { prop: 'createTime', labelKey: 'crm.customer.createTime', width: 160, sortable: 'create_time' },
]

const rowActions: ActionItem[] = [
  { key: 'detail', tip: 'common.action.detail' },
  { key: 'edit', tip: 'common.action.edit', perm: 'crm:customer:edit' },
]

function onRowAction(key: string, row: Customer) {
  if (key === 'detail') openDetail(row)
  else if (key === 'edit') openEdit(row)
  else if (key === 'delete') void remove(row)
}

const typeOpts = useDictOptions('customer_type')
const gradeOpts = useDictOptions('customer_grade')
const supplyOpts = useDictOptions('supply_category')

const dialogVisible = ref(false)
const dialogTitle = ref('')
const formRef = ref<FormInstance>()
const saving = ref(false)
const editingId = ref<number | null>(null)
const form = reactive({
  version: undefined as number | undefined,
  name: '',
  partnerTypes: ['customer'] as ('customer' | 'supplier')[],
  code: '',
  customerType: '',
  taxNo: '',
  // FB202612170001 §四.4：旧证开关——勾选 = 跳过税号 18 位统一社会信用代码校验（人工审核）
  taxLegacy: false,
  grade: '',
  status: 'enabled' as 'enabled' | 'disabled',
  address: '',
  country: '',
  province: '',
  city: '',
  bankName: '',
  bankAccount: '',
  payOrg: '',
  contactPerson: '',
  contactPhone: '',
  supplyCategories: [] as string[],
  supplierRating: '',
  remark: '',
})

watch(
  () => form.partnerTypes.includes('supplier'),
  (isSupplier) => {
    if (!isSupplier) form.supplyCategories = []
  },
)

// FB202612170001 §四.4：税号默认按 18 位统一社会信用代码校验（GB 32100-2015 字符集，
// 大小写不敏感，与后端 USCC_RE 同口径）；「旧证」勾选 → 跳过校验（人工审核口径）。
const USCC_RE = /^[0-9A-HJ-NPQRTUWXY]{2}\d{6}[0-9A-HJ-NPQRTUWXY]{10}$/i
const taxNoRules = computed(() =>
  form.taxLegacy
    ? []
    : [
        {
          validator: (_rule: unknown, value: string, callback: (err?: Error) => void) => {
            const v = (value || '').trim()
            if (v && !USCC_RE.test(v)) {
              callback(new Error(t('crm.customer.taxNoInvalid')))
              return
            }
            callback()
          },
          trigger: 'blur',
        },
      ],
)
// 勾选/取消「旧证」时清掉税号的旧校验态（否则勾上后红字仍挂着）
watch(
  () => form.taxLegacy,
  () => formRef.value?.clearValidate(['taxNo']),
)
// 勾选/取消「旧证」时清掉税号的旧校验态（否则勾上后红字仍挂着）
watch(
  () => form.taxLegacy,
  () => formRef.value?.clearValidate(['taxNo']),
)

const detailVisible = ref(false)
const detailId = ref<number | null>(null)

function openDetail(row: Customer) {
  detailId.value = row.id
  detailVisible.value = true
}

// 从任务/合同等详情的"关联客户"链接跳入：/crm/customers?detail=<id> 直接打开详情抽屉
// （immediate 会在子组件挂载前打开抽屉导致子 watch 不触发，故首跳在 onMounted 里处理）
watch(
  () => route.query.detail,
  (v) => {
    const id = Number(v)
    if (!id) return
    detailId.value = id
    detailVisible.value = true
    router.replace({ query: { ...route.query, detail: undefined } })
  },
)

onMounted(() => {
  const id = Number(route.query.detail)
  if (!id) return
  detailId.value = id
  detailVisible.value = true
  router.replace({ query: { ...route.query, detail: undefined } })
})

const importVisible = ref(false)
const importFile = ref<File | null>(null)

function dialogSnapshot() {
  return {
    ...form,
    partnerTypes: [...form.partnerTypes].sort(),
    supplyCategories: [...(form.supplyCategories ?? [])].sort(),
  }
}

const { isDirty: isDialogDirty, markClean: markDialogClean } = useDirtyGuard(
  () => (dialogVisible.value ? dialogSnapshot() : null),
)

async function onDialogCancelClick() {
  if (!isDialogDirty() || (await confirmDiscard())) dialogVisible.value = false
}

function onDialogBeforeClose(done: () => void) {
  if (!isDialogDirty()) {
    done()
    return
  }
  void confirmDiscard().then((ok) => {
    if (ok) done()
  })
}

function openCreate() {
  editingId.value = null
  dialogTitle.value = t('crm.customer.create')
  Object.assign(form, {
    version: undefined,
    name: '',
    partnerTypes: ['customer'],
    code: '',
    customerType: '',
    taxNo: '',
    taxLegacy: false,
    grade: '',
    status: 'enabled',
    address: '',
    country: '',
    province: '',
    city: '',
    bankName: '',
    bankAccount: '',
    payOrg: '',
    contactPerson: '',
    contactPhone: '',
    supplyCategories: [] as string[],
    supplierRating: '',
    remark: '',
  })
  markDialogClean()
  dialogVisible.value = true
  // FB202612170001 §四.1 残留：重开对话框清除上一次校验错误（否则旧红字残留到再次输入）
  nextTick(() => formRef.value?.clearValidate())
}

function openEdit(row: Customer) {
  editingId.value = row.id
  dialogTitle.value = t('crm.customer.edit')
  Object.assign(form, {
    version: row.version ?? undefined,
    name: row.name,
    partnerTypes:
      row.partnerType === 'both' ? ['customer', 'supplier'] : [row.partnerType ?? 'customer'],
    code: row.code ?? '',
    customerType: row.customerType ?? '',
    taxNo: row.taxNo ?? '',
    taxLegacy: row.taxLegacy ?? false,
    grade: row.grade ?? '',
    status: row.status,
    address: row.address ?? '',
    country: row.country ?? '',
    province: row.province ?? '',
    city: row.city ?? '',
    bankName: row.bankName ?? '',
    bankAccount: row.bankAccount ?? '',
    payOrg: row.payOrg ?? '',
    contactPerson: row.contactPerson ?? '',
    contactPhone: row.contactPhone ?? '',
    supplyCategories: row.supplyCategories ?? (row.supplyCategory ?? '').split(',').filter(Boolean),
    supplierRating: row.supplierRating ?? '',
    remark: row.remark ?? '',
  })
  markDialogClean()
  dialogVisible.value = true
  // 同 openCreate：重开时清除上一次校验错误状态
  nextTick(() => formRef.value?.clearValidate())
}

async function save() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return
  saving.value = true
  try {
    const { partnerTypes, supplyCategories, ...values } = form
    const payload = {
      ...values,
      partnerType: (partnerTypes.length === 2
        ? 'both'
        : (partnerTypes[0] ?? 'customer')) as Customer['partnerType'],
      supplyCategories,
    }
    if (editingId.value) await updateCustomer(editingId.value, payload)
    else await createCustomer(payload)
    recordSmartHistory('crm.customer.country', form.country)
    recordSmartHistory('crm.customer.province', form.province)
    recordSmartHistory('crm.customer.city', form.city)
    recordSmartHistory('crm.customer.bankName', form.bankName)
    recordSmartHistory('crm.customer.payOrg', form.payOrg)
    ElMessage.success(t('common.message.saveSuccess'))
    markDialogClean()
    dialogVisible.value = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    saving.value = false
  }
}

async function remove(row: Customer) {
  try {
    await ElMessageBox.confirm(t('common.message.deleteConfirm'), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteCustomer(row.id)
    ElMessage.success(t('common.message.deleteSuccess'))
    list.refresh()
  } catch {
    /* http notifies */
  }
}

function onImportFile(file: UploadFile) {
  importFile.value = file.raw ?? null
}

async function doImport() {
  if (!importFile.value) return
  try {
    await importCustomers(importFile.value)
    ElMessage.success(t('common.message.importSuccess'))
    importVisible.value = false
    importFile.value = null
    list.refresh()
  } catch {
    /* http notifies */
  }
}
</script>

<template>
  <div class="customer-page">
    <ListPage class="page-body" :title="t('crm.customer.title')" :loading="list.loading.value">
      <template #actions>
        <el-button v-permission="'crm:customer:create'" type="primary" @click="openCreate">
          {{ t('crm.customer.create') }}
        </el-button>
        <ExportButton
          v-permission="'crm:customer:list:export'"
          :export-fn="() => list.exportList()"
        />
        <el-button v-permission="'crm:customer:import'" @click="importVisible = true">
          {{ t('common.action.import') }}
        </el-button>
        <el-button v-permission="'crm:customer:import'" @click="downloadCustomerTemplate()">
          {{ t('common.action.downloadTemplate') }}
        </el-button>
      </template>

      <template #searchBar>
        <SearchBar
          v-model="searchModel"
          :fields="searchFields"
          @search="list.search()"
          @reset="onReset"
        />
      </template>

      <template #statusTabs>
        <StatusTabs
          :tabs="statusTabs"
          :model-value="String(list.query.status)"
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
          row-key="id"
          @update:page="list.setPage"
          @update:size="list.setSize"
          @sort-change="list.onSortChange"
        >
          <template #status="{ row }">
            <StatusTag :status="String(row.status)" i18n-prefix="common.status" />
          </template>
          <template #code="{ row }">
            <el-button link type="primary" @click="openDetail(row)">{{ row.code }}</el-button>
          </template>
          <template #name="{ row }">
            <el-button link type="primary" @click="openDetail(row)">{{ row.name }}</el-button>
          </template>
          <template #customerType="{ row }">
            {{
              typeOpts.opts.value.find((x) => x.value === row.customerType)?.label ||
              row.customerType ||
              '-'
            }}
          </template>
          <template #partnerType="{ row }">
            <el-tag size="small" effect="plain">{{
              t(
                `crm.customer.partnerType${String(row.partnerType || 'customer')
                  .charAt(0)
                  .toUpperCase()}${String(row.partnerType || 'customer').slice(1)}`,
              )
            }}</el-tag>
          </template>
          <template #grade="{ row }">
            {{ gradeOpts.opts.value.find((x) => x.value === row.grade)?.label || row.grade || '-' }}
          </template>
          <template #extraColumns>
            <el-table-column
              :label="t('common.action.operate')"
              width="130"
              fixed="right"
              align="center"
              header-align="center"
            >
              <template #default="{ row }">
                <ActionBar :actions="rowActions" @select="(k) => onRowAction(k, row)" />
              </template>
            </el-table-column>
          </template>
        </ListTable>
      </template>
    </ListPage>
  </div>

  <el-dialog
    v-model="dialogVisible"
    :title="dialogTitle"
    width="var(--bs-layout-dialog-md)"
    append-to-body
    :before-close="onDialogBeforeClose"
  >
    <el-form ref="formRef" :model="form" label-width="120px">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item
            :label="t('crm.customer.name')"
            prop="name"
            :rules="[{ required: true, message: t('common.form.required') }]"
          >
            <el-input v-model="form.name" :placeholder="t('crm.customer.placeholderName')" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item
            :label="t('crm.customer.partnerType')"
            prop="partnerTypes"
            :rules="[{ required: true, type: 'array', min: 1, message: t('common.form.required') }]"
          >
            <el-checkbox-group v-model="form.partnerTypes" class="checkbox-options">
              <el-checkbox value="customer">{{
                t('crm.customer.partnerTypeCustomer')
              }}</el-checkbox>
              <el-checkbox value="supplier">{{
                t('crm.customer.partnerTypeSupplier')
              }}</el-checkbox>
            </el-checkbox-group>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.code')">
            <el-input v-model="form.code" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.customerType')">
            <el-select
              v-model="form.customerType"
              clearable
              filterable
              :placeholder="t('common.form.placeholderSelect')"
              style="width: 100%"
            >
              <el-option
                v-for="o in typeOpts.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.taxNo')" :rules="taxNoRules">
            <el-input v-model="form.taxNo" :placeholder="t('crm.customer.placeholderTaxNo')" />
          </el-form-item>
          <!-- FB202612170001 §四.4：旧证开关——勾选跳过格式校验，直接放行给审批人审核 -->
          <el-checkbox v-model="form.taxLegacy" class="tax-legacy-check">
            {{ t('crm.customer.taxLegacy') }}
          </el-checkbox>
          <div v-if="form.taxLegacy" class="tax-legacy-hint">{{ t('crm.customer.taxLegacyHint') }}</div>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.grade')">
            <el-select
              v-model="form.grade"
              clearable
              filterable
              :placeholder="t('common.form.placeholderSelect')"
              style="width: 100%"
            >
              <el-option
                v-for="o in gradeOpts.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.status')">
            <el-radio-group v-model="form.status">
              <el-radio value="enabled">{{ t('crm.customer.enabled') }}</el-radio>
              <el-radio value="disabled">{{ t('crm.customer.disabled') }}</el-radio>
            </el-radio-group>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('crm.customer.address')">
            <el-input v-model="form.address" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('crm.customer.country')">
            <SmartInput v-model="form.country" field="crm.customer.country" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('crm.customer.province')">
            <SmartInput v-model="form.province" field="crm.customer.province" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('crm.customer.city')">
            <SmartInput v-model="form.city" field="crm.customer.city" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.bankName')">
            <SmartInput v-model="form.bankName" field="crm.customer.bankName" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.bankAccount')">
            <el-input v-model="form.bankAccount" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.payOrg')">
            <SmartInput v-model="form.payOrg" field="crm.customer.payOrg" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.contactPerson')">
            <el-input v-model="form.contactPerson" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('crm.customer.contactPhone')">
            <el-input v-model="form.contactPhone" :maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="12" v-if="form.partnerTypes.includes('supplier')">
          <el-form-item :label="t('crm.customer.supplyCategory')">
            <el-checkbox-group v-model="form.supplyCategories" class="checkbox-options">
              <el-checkbox v-for="o in supplyOpts.opts.value" :key="o.value" :value="o.value">
                {{ o.label }}
              </el-checkbox>
            </el-checkbox-group>
          </el-form-item>
        </el-col>
        <el-col :span="12" v-if="form.partnerTypes.includes('supplier')">
          <el-form-item :label="t('crm.customer.supplierRating')">
            <el-select
              v-model="form.supplierRating"
              clearable
              :placeholder="t('common.form.placeholderSelect')"
              style="width: 100%"
            >
              <el-option
                v-for="o in gradeOpts.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('crm.customer.remark')">
            <el-input v-model="form.remark" type="textarea" :rows="2" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="onDialogCancelClick">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{
        t('common.action.save')
      }}</el-button>
    </template>
  </el-dialog>

  <CustomerDetailDrawer v-model="detailVisible" :customer-id="detailId" @deleted="detailVisible = false; list.refresh()" />

  <el-dialog
    v-model="importVisible"
    :title="t('crm.customer.importTitle')"
    width="var(--bs-layout-dialog-xs)"
    append-to-body
  >
    <p class="import-tip">{{ t('crm.customer.importTip') }}</p>
    <el-upload :auto-upload="false" :limit="1" accept=".xlsx,.xls" :on-change="onImportFile">
      <el-button>{{ t('common.action.select') }}</el-button>
    </el-upload>
    <template #footer>
      <el-button @click="importVisible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" @click="doImport">{{ t('common.action.import') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.customer-page {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
}

/* FB202612170001 §四.4：旧证开关与提示 */
.tax-legacy-check {
  margin-top: -4px;
}

.tax-legacy-hint {
  margin-top: 2px;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
  line-height: 1.5;
}

.page-body {
  flex: 1;
  min-height: 0;
}

.page-body.list-page {
  height: auto;
}

.checkbox-options {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-1) var(--bs-space-4);
}

.checkbox-options :deep(.el-checkbox) {
  margin-right: 0;
}

.import-tip {
  margin-bottom: var(--bs-space-2);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
