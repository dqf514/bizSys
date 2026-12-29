<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import {
  addShipmentEvent,
  addShipmentLeg,
  getShipmentEvents,
  getShipmentLegs,
  getShipmentRelations,
  linkShipmentFreight,
  setShipmentLegStatus,
} from '@/api/project'

defineOptions({ name: 'ShipmentDetailPanel' })

const props = defineProps<{
  row: Record<string, unknown>
  reload: () => Promise<void>
}>()

const { t } = useI18n()
const router = useRouter()
const NS = 'project.shipmentExt'

const sid = computed(() => Number(props.row.id || 0))
const mainLocked = computed(() => ['signed', 'void'].includes(String(props.row.status || '')))

const loading = ref(false)
const legs = ref<Record<string, unknown>[]>([])
const events = ref<Record<string, unknown>[]>([])
const rel = ref<{ freights: Record<string, unknown>[]; sampleHandovers: Record<string, unknown>[]; prototypeLoans: Record<string, unknown>[] }>({
  freights: [],
  sampleHandovers: [],
  prototypeLoans: [],
})
const tab = ref('legs')

const legColumns: ListColumn[] = [
  { prop: 'legNo', labelKey: `${NS}.legNo`, width: 145 },
  { prop: 'destination', labelKey: `${NS}.destination`, minWidth: 140, showOverflowTooltip: true },
  { prop: 'carrier', labelKey: `${NS}.carrier`, width: 110 },
  { prop: 'trackingNo', labelKey: `${NS}.trackingNo`, width: 120 },
  { prop: 'vehicleNo', labelKey: `${NS}.vehicleNo`, width: 100 },
  { prop: 'status', labelKey: 'common.form.status', width: 105, slot: 'legStatus' },
]

const evColumns: ListColumn[] = [
  { prop: 'happenAt', labelKey: `${NS}.happenAt`, width: 160 },
  { prop: 'eventType', labelKey: `${NS}.eventType`, width: 135, slot: 'eventType' },
  { prop: 'locationText', labelKey: `${NS}.location`, width: 130 },
  { prop: 'quantity', labelKey: `${NS}.quantity`, width: 85 },
  { prop: 'operatorName', labelKey: `${NS}.operator`, width: 100 },
  { prop: 'description', labelKey: `${NS}.description`, minWidth: 200, showOverflowTooltip: true },
]

const freightCols: ListColumn[] = [
  { prop: 'freightNo', labelKey: `${NS}.freightNo`, width: 150 },
  { prop: 'plateNo', labelKey: `${NS}.plateNo`, width: 110 },
  { prop: 'driverName', labelKey: `${NS}.driver`, width: 100 },
  { prop: 'docDeposited', labelKey: `${NS}.docDeposit`, width: 100, slot: 'doc' },
  { prop: 'phoneDeposited', labelKey: `${NS}.phoneDeposit`, width: 100 },
  { prop: 'status', labelKey: 'common.form.status', width: 110 },
]

async function loadAll() {
  if (!sid.value) return
  loading.value = true
  try {
    const [l, e, r] = await Promise.all([
      getShipmentLegs(sid.value),
      getShipmentEvents(sid.value),
      getShipmentRelations(sid.value),
    ])
    legs.value = l.items
    events.value = e.items
    rel.value = r
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

onMounted(() => void loadAll())

const legDlg = reactive({ visible: false, carrier: '', trackingNo: '', vehicleNo: '', driverName: '', driverPhone: '', origin: '', destination: '' })
async function submitLeg() {
  loading.value = true
  try {
    await addShipmentLeg(sid.value, { ...legDlg })
    ElMessage.success(t('common.message.operationSuccess'))
    legDlg.visible = false
    await loadAll()
    await props.reload()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function nextLegStatus(l: Record<string, unknown>, toStatus: string) {
  let extra: Record<string, unknown> = {}
  if (toStatus === 'exception' || toStatus === 'cancelled') {
    try {
      const { value } = await ElMessageBox.prompt(t(`${NS}.statusNotePrompt`), t(`${NS}.updateLegStatus`), {
        inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.noteRequired`)),
      })
      extra = { description: value, ...(toStatus === 'exception' ? { exceptionType: 'damage' } : {}) }
    } catch {
      return
    }
  }
  try {
    await setShipmentLegStatus(sid.value, Number(l.id), { status: toStatus, ...extra })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadAll()
  } catch {
    /* http notified */
  }
}

const evDlg = reactive({ visible: false, eventType: 'arrive_node', locationText: '', quantity: undefined as number | undefined, description: '' })
async function submitEvent() {
  loading.value = true
  try {
    await addShipmentEvent(sid.value, { ...evDlg })
    ElMessage.success(t('common.message.operationSuccess'))
    evDlg.visible = false
    await loadAll()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function resolveEvent(ev: Record<string, unknown>) {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.resolvePrompt`), t(`${NS}.resolveException`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.noteRequired`)),
    })
    await addShipmentEvent(sid.value, { eventType: 'exception_resolved', refEventId: ev.id, description: value.trim() })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadAll()
    await props.reload()
  } catch {
    /* cancelled */
  }
}

async function linkFreightPrompt() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.freightIdPrompt`), t(`${NS}.linkFreight`), {
      inputValidator: (v) => (/^\d+$/.test(String(v || '').trim()) ? true : t(`${NS}.positiveIdTip`)),
    })
    await linkShipmentFreight(sid.value, Number(value.trim()))
    ElMessage.success(t('common.message.operationSuccess'))
    await loadAll()
    await props.reload()
  } catch {
    /* cancelled */
  }
}

function isResolved(e: Record<string, unknown>): boolean {
  const refId = Number(e.id)
  return events.value.some((x) => x.eventType === 'exception_resolved' && Number(x.refEventId) === refId)
}
</script>

<template>
  <div class="sh-ext">
    <el-alert :title="t(`${NS}.topTip`)" type="info" :closable="false" class="sh-tip" />
    <el-tabs v-model="tab">
      <el-tab-pane :label="`${t(`${NS}.tabLegs`)} (${legs.length})`" name="legs">
        <div class="toolbar">
          <el-button v-if="!mainLocked" size="small" type="primary" plain @click="legDlg.visible = true">
            {{ t(`${NS}.addLeg`) }}
          </el-button>
        </div>
        <ListTable :columns="legColumns" :data="legs" :loading="loading" :show-pagination="false" row-key="id">
          <template #legStatus="{ row: l }">
            <el-tag size="small">{{ t(`${NS}.legStatusMap.${l.status}`) }}</el-tag>
          </template>
          <template #extraColumns>
            <el-table-column :label="t('common.action.operate')" width="240" fixed="right">
              <template #default="{ row: l }">
                <template v-if="!mainLocked">
                  <el-button v-for="st in (l.allowedNext as string[] || [])" :key="st" link size="small" :type="st === 'exception' || st === 'cancelled' ? 'warning' : 'primary'" @click="nextLegStatus(l, st)">
                    {{ t(`${NS}.legStatusMap.${st}`) }}
                  </el-button>
                </template>
              </template>
            </el-table-column>
          </template>
        </ListTable>
      </el-tab-pane>

      <el-tab-pane :label="`${t(`${NS}.tabEvents`)} (${events.length})`" name="events">
        <div class="toolbar">
          <el-button size="small" type="primary" plain @click="evDlg.visible = true">{{ t(`${NS}.addEvent`) }}</el-button>
          <span class="muted-tip">{{ t(`${NS}.appendOnlyTip`) }}</span>
        </div>
        <ListTable :columns="evColumns" :data="events" :loading="loading" :show-pagination="false" row-key="id">
          <template #eventType="{ row: e }">
            <el-tag size="small" :type="e.eventType === 'reject' || e.eventType === 'damage' ? 'danger' : e.eventType === 'exception_resolved' ? 'success' : 'info'">
              {{ t(`${NS}.eventMap.${e.eventType}`) }}
            </el-tag>
          </template>
          <template #extraColumns>
            <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
              <template #default="{ row: e }">
                <el-button v-if="(e.eventType === 'reject' || e.eventType === 'damage') && !isResolved(e)" link type="warning" size="small" @click="resolveEvent(e)">
                  {{ t(`${NS}.resolveException`) }}
                </el-button>
              </template>
            </el-table-column>
          </template>
        </ListTable>
      </el-tab-pane>

      <el-tab-pane :label="t(`${NS}.tabRelations`)" name="relations">
        <div class="toolbar">
          <el-button size="small" type="primary" plain @click="linkFreightPrompt">{{ t(`${NS}.linkFreight`) }}</el-button>
          <el-button size="small" plain @click="router.push('/visitor/freights')">{{ t(`${NS}.goFreight`) }}</el-button>
        </div>
        <ListTable :columns="freightCols" :data="rel.freights" :show-pagination="false" row-key="id">
          <template #doc="{ row: f }">
            <el-tag size="small" :type="f.docDeposited ? 'success' : 'info'">{{ f.docDeposited ? 'Y' : '-' }}</el-tag>
          </template>
        </ListTable>

        <div class="sec-title">{{ t(`${NS}.sampleHandoverTitle`) }} ({{ rel.sampleHandovers.length }})</div>
        <ListTable :columns="[{ prop: 'handoverNo', labelKey: `${NS}.handoverNo`, width: 160 }, { prop: 'sampleName', labelKey: `${NS}.sampleName`, minWidth: 150 }, { prop: 'status', labelKey: 'common.form.status', width: 110 }]" :data="rel.sampleHandovers" :show-pagination="false" />

        <div class="sec-title">{{ t(`${NS}.loanTitle`) }} ({{ rel.prototypeLoans.length }})</div>
        <el-alert :title="t(`${NS}.loanTip`)" type="warning" :closable="false" class="sh-tip" />
        <ListTable :columns="[{ prop: 'loanNo', labelKey: `${NS}.loanNo`, width: 150 }, { prop: 'prototypeName', labelKey: `${NS}.sampleName`, minWidth: 150 }, { prop: 'dueDate', labelKey: `${NS}.dueDate`, width: 120 }, { prop: 'status', labelKey: 'common.form.status', width: 100 }]" :data="rel.prototypeLoans" :show-pagination="false" />
      </el-tab-pane>
    </el-tabs>

    <el-dialog v-model="legDlg.visible" :title="t(`${NS}.addLeg`)" width="var(--bs-layout-dialog-md)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.destination`)"><el-input v-model="legDlg.destination" maxlength="200" /></el-form-item>
        <el-form-item :label="t(`${NS}.carrier`)"><el-input v-model="legDlg.carrier" maxlength="64" /></el-form-item>
        <el-form-item :label="t(`${NS}.trackingNo`)"><el-input v-model="legDlg.trackingNo" maxlength="64" /></el-form-item>
        <el-form-item :label="t(`${NS}.vehicleNo`)"><el-input v-model="legDlg.vehicleNo" maxlength="32" /></el-form-item>
        <el-form-item :label="t(`${NS}.driver`)"><el-input v-model="legDlg.driverName" maxlength="64" /></el-form-item>
        <el-form-item :label="t(`${NS}.driverPhone`)"><el-input v-model="legDlg.driverPhone" inputmode="tel" maxlength="32" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="legDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitLeg">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="evDlg.visible" :title="t(`${NS}.addEvent`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.eventType`)">
          <el-select v-model="evDlg.eventType" style="width: 100%">
            <el-option v-for="et in ['depart', 'arrive_node', 'partial_sign', 'sign', 'return', 'reject', 'damage']" :key="et" :label="t(`${NS}.eventMap.${et}`)" :value="et" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.location`)"><el-input v-model="evDlg.locationText" maxlength="200" /></el-form-item>
        <el-form-item :label="t(`${NS}.quantity`)"><el-input-number v-model="evDlg.quantity" :min="0" style="width: 100%" /></el-form-item>
        <el-form-item :label="t(`${NS}.description`)" required><el-input v-model="evDlg.description" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="evDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitEvent">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sh-ext {
  margin-top: var(--bs-space-4);
  border-top: 1px solid var(--bs-color-border-subtle);
  padding-top: var(--bs-space-3);
}

.sh-tip {
  margin-bottom: var(--bs-space-3);
}

.toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  margin-bottom: var(--bs-space-2);
}

.muted-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.sec-title {
  margin: var(--bs-space-4) 0 var(--bs-space-2);
  font-weight: 600;
}
</style>
