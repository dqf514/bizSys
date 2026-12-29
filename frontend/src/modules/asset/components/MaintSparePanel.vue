<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ElMessage } from 'element-plus'
import { createMaintSpareReq, getMaintSpareReqs, listItems, recalcMaintSpareCost } from '@/api/asset'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'

defineOptions({ name: 'MaintSparePanel' })

const props = defineProps<{
  row: Record<string, unknown>
  reload: () => Promise<void>
}>()

const { t } = useI18n()
const router = useRouter()
const NS = 'asset.maintSpare'

const mid = computed(() => Number(props.row.id || 0))
const loading = ref(false)
const items = ref<Record<string, unknown>[]>([])
const reqs = ref<Record<string, unknown>[]>([])

const columns: ListColumn[] = [
  { prop: 'reqNo', labelKey: `${NS}.reqNo`, width: 150 },
  { prop: 'itemCode', labelKey: `${NS}.itemCode`, width: 120 },
  { prop: 'itemName', labelKey: `${NS}.itemName`, minWidth: 170 },
  { prop: 'reqQty', labelKey: `${NS}.reqQty`, width: 100 },
  { prop: 'issuedQty', labelKey: `${NS}.issuedQty`, width: 100 },
  { prop: 'reqStatus', labelKey: `${NS}.reqStatus`, width: 130 },
]

const dlg = reactive({ visible: false, itemId: undefined as number | undefined, qty: 1, saving: false })
const itemOpts = ref<{ label: string; value: number }[]>([])

async function load() {
  if (!mid.value) return
  loading.value = true
  try {
    const d = await getMaintSpareReqs(mid.value)
    items.value = d.items
    reqs.value = d.reqs
  } catch {
    items.value = []
  } finally {
    loading.value = false
  }
}

async function searchItems(q: string) {
  try {
    const d = await listItems({ page: 1, size: 30, q: q || '' })
    itemOpts.value = (d.items || []).map((it) => ({
      label: `${it.code} ${it.name}`,
      value: it.id,
    }))
  } catch {
    itemOpts.value = []
  }
}

async function submitSpare() {
  if (!dlg.itemId || dlg.qty <= 0) {
    ElMessage.warning(t(`${NS}.pickItemTip`))
    return
  }
  dlg.saving = true
  try {
    await createMaintSpareReq(mid.value, {
      items: [{ itemId: dlg.itemId, reqQty: dlg.qty, purpose: `${t(NS)} ${props.row.orderNo || ''}` }],
    })
    ElMessage.success(t(`${NS}.createdTip`))
    dlg.visible = false
    await load()
  } catch {
    /* http notified */
  } finally {
    dlg.saving = false
  }
}

async function recalcCost() {
  loading.value = true
  try {
    const res = await recalcMaintSpareCost(mid.value)
    ElMessage.success(t(`${NS}.costDoneTip`, { old: res.previousCost, cost: res.cost }))
    await props.reload()
    await load()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
  void searchItems('')
})
</script>

<template>
  <div v-loading="loading" class="maint-spare">
    <el-alert :title="t(`${NS}.tip`)" type="info" :closable="false" class="sp-tip" />
    <div class="sp-bar">
      <el-button size="small" type="primary" plain @click="dlg.visible = true; searchItems('')">{{ t(`${NS}.createDraft`) }}</el-button>
      <el-button size="small" plain @click="recalcCost">{{ t(`${NS}.recalcCost`) }}</el-button>
      <el-button size="small" link type="primary" @click="router.push('/asset/material-reqs')">{{ t(`${NS}.goMaterialReq`) }}</el-button>
    </div>
    <ListTable :columns="columns" :data="items" :show-pagination="false" />
    <p class="sp-note">{{ t(`${NS}.summaryNote`, { reqs: reqs.length }) }}</p>

    <el-dialog v-model="dlg.visible" :title="t(`${NS}.createDraft`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.itemName`)" required>
          <el-select v-model="dlg.itemId" filterable remote :remote-method="searchItems" style="width: 100%">
            <el-option v-for="o in itemOpts" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.reqQty`)" required>
          <el-input-number v-model="dlg.qty" :min="1" :precision="0" style="width: 100%" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="dlg.saving" @click="submitSpare">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.maint-spare {
  margin-top: var(--bs-space-4);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-3);
}

.sp-tip {
  margin-bottom: var(--bs-space-2);
}

.sp-bar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.sp-note {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}
</style>
