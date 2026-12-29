<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { portalMe } from '@/api/portal'
import { portalRequest } from '@/api/portalHttp'

defineOptions({ name: 'PortalSupplierCollab' })

const { t } = useI18n()
const NS = 'portal.portal.supplierCollab'

const loading = ref(false)
const canProfile = ref(false)
const canOs = ref(false)
const activeTab = ref('profile')

const profile = ref<Record<string, unknown> | null>(null)
const certs = ref<Record<string, unknown>[]>([])
const rects = ref<Record<string, unknown>[]>([])
const osList = ref<Record<string, unknown>[]>([])

const contactForm = reactive({ contactPerson: '', contactPhone: '', contactName: '', email: '' })
const certDlg = reactive({
  visible: false,
  certType: 'cnas',
  certNo: '',
  issuingBody: '',
  validTo: '',
  scopeText: '',
})
const fileInputs = ref<Record<number, HTMLInputElement | null>>({})

const progressDlg = reactive({ visible: false, osId: 0, nodeCode: 'machining', note: '', pct: 50, expected: '' })
const rectDlg = reactive({ visible: false, ncrId: 0, containment: '', rootCause: '', corrective: '' })

function setFileRef(cid: number, el: unknown) {
  fileInputs.value[cid] = (el as HTMLInputElement | null) ?? null
}

async function loadProfileData() {
  const p = await portalRequest<Record<string, unknown>>({ url: '/supplier/profile', method: 'get' })
  profile.value = p
  const comp = (p.company || {}) as Record<string, unknown>
  contactForm.contactPerson = String(comp.contactPerson || '')
  contactForm.contactPhone = String(comp.contactPhone || '')
  contactForm.contactName = String((p.account as Record<string, unknown>)?.contactName || '')
  const ct = await portalRequest<{ items: Record<string, unknown>[] }>({ url: '/supplier/certs', method: 'get' })
  certs.value = ct.items || []
  const rc = await portalRequest<{ items: Record<string, unknown>[] }>({ url: '/supplier/rectifications', method: 'get' })
  rects.value = rc.items || []
}

async function loadOsData() {
  const os = await portalRequest<{ items: Record<string, unknown>[] }>({ url: '/supplier/outsourcing', method: 'get' })
  osList.value = os.items || []
}

onMounted(async () => {
  loading.value = true
  try {
    const me = await portalMe()
    const scopes = String(me.permScope || '').split(',').map((s) => s.trim())
    canProfile.value = scopes.includes('supplier_profile')
    canOs.value = scopes.includes('outsourcing')
    if (canProfile.value) {
      activeTab.value = 'profile'
      await loadProfileData()
    } else if (canOs.value) {
      activeTab.value = 'outsourcing'
      await loadOsData()
    }
  } catch {
    /* portalHttp notified */
  } finally {
    loading.value = false
  }
})

async function saveContact() {
  try {
    await portalRequest({ url: '/supplier/profile/contact', method: 'put', data: { ...contactForm } })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadProfileData()
  } catch {
    /* portalHttp notified */
  }
}

async function submitCert() {
  if (!certDlg.certNo.trim()) {
    ElMessage.warning(t(`${NS}.certNoRequired`))
    return
  }
  try {
    await portalRequest({ url: '/supplier/certs', method: 'post', data: { ...certDlg } })
    ElMessage.success(t(`${NS}.certSubmittedTip`))
    certDlg.visible = false
    await loadProfileData()
  } catch {
    /* portalHttp notified */
  }
}

function openCertFile(cid: number) {
  fileInputs.value[cid]?.click()
}

async function onCertFile(cid: number, ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  if (!f) return
  const fd = new FormData()
  fd.append('file', f)
  try {
    await portalRequest({
      url: `/supplier/certs/${cid}/attachment`,
      method: 'post',
      data: fd,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadProfileData()
  } catch {
    /* portalHttp notified */
  } finally {
    input.value = ''
  }
}

function openRect(r: Record<string, unknown>) {
  rectDlg.ncrId = Number(r.id || 0)
  rectDlg.containment = String(r.containment || '')
  rectDlg.rootCause = String(r.rootCause || '')
  rectDlg.corrective = ''
  rectDlg.visible = true
}

async function submitRect() {
  if (!rectDlg.containment.trim() || !rectDlg.rootCause.trim() || !rectDlg.corrective.trim()) {
    ElMessage.warning(t(`${NS}.rectRequiredTip`))
    return
  }
  try {
    await portalRequest({
      url: `/supplier/rectifications/${rectDlg.ncrId}/submit`,
      method: 'post',
      data: { containment: rectDlg.containment, rootCause: rectDlg.rootCause, corrective: rectDlg.corrective },
    })
    ElMessage.success(t(`${NS}.rectSubmittedTip`))
    rectDlg.visible = false
    await loadProfileData()
  } catch {
    /* portalHttp notified */
  }
}

function openProgress(os: Record<string, unknown>) {
  progressDlg.osId = Number(os.id || 0)
  progressDlg.nodeCode = 'machining'
  progressDlg.note = ''
  progressDlg.pct = 50
  progressDlg.expected = ''
  progressDlg.visible = true
}

async function submitProgress() {
  if (!progressDlg.note.trim()) {
    ElMessage.warning(t(`${NS}.progressNoteRequired`))
    return
  }
  try {
    await portalRequest({
      url: `/supplier/outsourcing/${progressDlg.osId}/progress`,
      method: 'post',
      data: {
        nodeCode: progressDlg.nodeCode,
        note: progressDlg.note,
        progressPct: progressDlg.pct,
        expectedFinishDate: progressDlg.expected || undefined,
      },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    progressDlg.visible = false
    await loadOsData()
  } catch {
    /* portalHttp notified */
  }
}

async function confirmHo(os: Record<string, unknown>, ho: Record<string, unknown>) {
  try {
    await portalRequest({
      url: `/supplier/outsourcing/${os.id}/handovers/${ho.id}/confirm`,
      method: 'post',
      data: {},
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await loadOsData()
  } catch {
    /* portalHttp notified */
  }
}

const rectStatusLabel = computed(() => t(`${NS}.statusNote`))
</script>

<template>
  <div v-loading="loading" class="supplier-collab">
    <h2 class="sc-title">{{ t(`${NS}.title`) }}</h2>
    <el-empty v-if="!canProfile && !canOs && !loading" :description="t(`${NS}.noScopeTip`)" />

    <el-tabs v-if="canProfile || canOs" v-model="activeTab">
      <el-tab-pane v-if="canProfile" :label="t(`${NS}.tabProfile`)" name="profile">
        <template v-if="profile">
          <div class="sc-card">
            <div class="sc-subtitle">{{ t(`${NS}.companyInfo`) }}</div>
            <p>
              {{ (profile.company as Record<string, unknown>).name }} ({{ (profile.company as Record<string, unknown>).taxNo }})
            </p>
            <p>
              {{ t(`${NS}.admitStatus`) }}:
              {{ (profile.admission as Record<string, unknown>).admitStatus || '-' }} ·
              {{ (profile.admission as Record<string, unknown>).lifecycleState }}
            </p>
            <el-form label-position="top" class="contact-form">
              <el-row :gutter="12">
                <el-col :span="12">
                  <el-form-item :label="t(`${NS}.contactPerson`)">
                    <el-input v-model="contactForm.contactPerson" maxlength="64" />
                  </el-form-item>
                </el-col>
                <el-col :span="12">
                  <el-form-item :label="t(`${NS}.contactPhone`)">
                    <el-input v-model="contactForm.contactPhone" inputmode="tel" maxlength="32" />
                  </el-form-item>
                </el-col>
              </el-row>
              <el-button type="primary" size="small" @click="saveContact">{{ t(`${NS}.saveContact`) }}</el-button>
            </el-form>
          </div>

          <div class="sc-card">
            <div class="sc-header">
              <span class="sc-subtitle">{{ t(`${NS}.certList`) }}</span>
              <el-button type="primary" size="small" plain @click="certDlg.visible = true">{{ t(`${NS}.submitCert`) }}</el-button>
            </div>
            <el-table :data="certs" border size="small">
              <el-table-column prop="certType" :label="t(`${NS}.certType`)" width="120" />
              <el-table-column prop="certNo" :label="t(`${NS}.certNo`)" width="160" />
              <el-table-column prop="validTo" :label="t(`${NS}.validTo`)" width="120" />
              <el-table-column :label="t('common.form.status')" width="150">
                <template #default="{ row }">
                  <el-tag size="small" :type="row.status === 'valid' ? 'success' : row.status === 'pending_review' ? 'warning' : 'info'">
                    {{ row.status }}
                  </el-tag>
                </template>
              </el-table-column>
              <el-table-column :label="t('common.action.operate')" width="110">
                <template #default="{ row }">
                  <input :ref="(el) => setFileRef(Number(row.id), el)" type="file" style="display: none" @change="(e: Event) => onCertFile(Number(row.id), e)" />
                  <el-button link type="primary" size="small" @click="openCertFile(Number(row.id))">
                    {{ t(`${NS}.uploadFile`) }}
                  </el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>

          <div class="sc-card">
            <div class="sc-subtitle">{{ t(`${NS}.rectList`) }}</div>
            <p class="sc-tip">{{ rectStatusLabel }}</p>
            <el-table :data="rects" border size="small">
              <el-table-column prop="ncrNo" label="NCR" width="150" />
              <el-table-column prop="description" :label="t(`${NS}.description`)" min-width="200" show-overflow-tooltip />
              <el-table-column prop="dueDate" :label="t(`${NS}.dueDate`)" width="110" />
              <el-table-column prop="status" :label="t('common.form.status')" width="100" />
              <el-table-column :label="t('common.action.operate')" width="110">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="openRect(row)">{{ t(`${NS}.submitRect`) }}</el-button>
                </template>
              </el-table-column>
            </el-table>
          </div>
        </template>
      </el-tab-pane>

      <el-tab-pane v-if="canOs" :label="t(`${NS}.tabOutsourcing`)" name="outsourcing">
        <div v-for="os in osList" :key="Number(os.id)" class="sc-card">
          <div class="sc-header">
            <b>{{ os.orderNo }} · {{ os.partNo }} ({{ os.revision || '-' }})</b>
            <el-tag size="small">{{ os.status }}</el-tag>
          </div>
          <p class="sc-tip">{{ t(`${NS}.qtyLabel`) }}: {{ os.qty }} · {{ t(`${NS}.promisedDate`) }}: {{ os.promisedDate || '-' }}</p>
          <p v-if="os.content" class="sc-tip">{{ os.content }}</p>
          <div class="os-actions">
            <el-button type="primary" size="small" plain @click="openProgress(os)">{{ t(`${NS}.reportProgress`) }}</el-button>
          </div>
          <el-table :data="(os.handovers as Record<string, unknown>[])" size="small" border>
            <el-table-column prop="handoverNo" label="No." width="160" />
            <el-table-column :label="t(`${NS}.hoConfirmed`)" min-width="220">
              <template #default="{ row }">
                P:{{ row.projectConfirmed ? 'Y' : '-' }} / W:{{ row.warehouseConfirmed ? 'Y' : '-' }} / S:{{ row.supplierConfirmed ? 'Y' : '-' }}
              </template>
            </el-table-column>
            <el-table-column :label="t('common.action.operate')" width="140">
              <template #default="{ row }">
                <el-button v-if="!row.supplierConfirmed" link type="primary" size="small" @click="confirmHo(os, row)">
                  {{ t(`${NS}.confirmSupplierPart`) }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </div>
        <el-empty v-if="!osList.length" />
      </el-tab-pane>
    </el-tabs>

    <!-- 提交证照弹窗 -->
    <el-dialog v-model="certDlg.visible" :title="t(`${NS}.submitCert`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-alert :title="t(`${NS}.certReviewTip`)" type="info" :closable="false" class="sc-alert" />
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.certType`)" required>
          <el-select v-model="certDlg.certType" style="width: 100%">
            <el-option label="CNAS" value="cnas" />
            <el-option label="CMA" value="cma" />
            <el-option label="ISO 9001" value="iso9001" />
            <el-option label="IATF 16949" value="iatf16949" />
            <el-option :label="t(`${NS}.certTypeOther`)" value="other" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.certNo`)" required>
          <el-input v-model="certDlg.certNo" maxlength="64" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.issuingBody`)">
          <el-input v-model="certDlg.issuingBody" maxlength="120" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.validTo`)">
          <el-date-picker v-model="certDlg.validTo" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.scopeText`)" >
          <el-input v-model="certDlg.scopeText" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="certDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitCert">{{ t('common.action.submit') }}</el-button>
      </template>
    </el-dialog>

    <!-- 整改说明弹窗 -->
    <el-dialog v-model="rectDlg.visible" :title="t(`${NS}.submitRect`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.containment`)" required>
          <el-input v-model="rectDlg.containment" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.rootCause`)" required>
          <el-input v-model="rectDlg.rootCause" type="textarea" :rows="2" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.corrective`)" required>
          <el-input v-model="rectDlg.corrective" type="textarea" :rows="2" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="rectDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitRect">{{ t('common.action.submit') }}</el-button>
      </template>
    </el-dialog>

    <!-- 进度填报弹窗 -->
    <el-dialog v-model="progressDlg.visible" :title="t(`${NS}.reportProgress`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.nodeLabel`)">
          <el-select v-model="progressDlg.nodeCode" style="width: 100%">
            <el-option label="machining" value="machining" />
            <el-option label="first_piece" value="first_piece" />
            <el-option label="ship_return" value="ship_return" />
          </el-select>
        </el-form-item>
        <el-form-item :label="t(`${NS}.progressPct`)">
          <el-input-number v-model="progressDlg.pct" :min="0" :max="100" :precision="0" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.expectedDate`)">
          <el-date-picker v-model="progressDlg.expected" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.progressNote`)" required>
          <el-input v-model="progressDlg.note" type="textarea" :rows="3" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="progressDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitProgress">{{ t('common.action.submit') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.supplier-collab {
  max-width: var(--bs-layout-content-max-width, 1200px);
  margin: 0 auto;
  padding: var(--bs-layout-content-padding, 16px);
}

.sc-title {
  margin: 0 0 var(--bs-space-3);
  font-size: var(--bs-typography-font-size-xl);
  color: var(--bs-color-fg-default);
}

.sc-card {
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  padding: var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
}

.sc-subtitle {
  font-weight: 600;
  margin-bottom: var(--bs-space-2);
}

.sc-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: var(--bs-space-2);
}

.sc-tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.sc-alert {
  margin-bottom: var(--bs-space-3);
}

.os-actions {
  margin: var(--bs-space-2) 0;
}
</style>
