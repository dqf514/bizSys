<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import PageHeader from '@/components/common/PageHeader.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import { useAuthStore } from '@/stores/auth'
import { listRoles } from '@/api/admin'
import {
  createLearningRecord,
  getLearningMaterials,
  getLearningPreview,
  getLearningRecords,
  reviewLearningRecord,
  syncLearningToAi,
} from '@/api/hrTraining'

defineOptions({ name: 'LearningGarden' })

const { t } = useI18n()
const auth = useAuthStore()
const NS = 'hr.learning'

const canReview = auth.hasPerm('hr:learning:review')
const canSyncAi = auth.hasPerm('admin:ai:knowledge')

const tab = ref('materials')
const loading = ref(false)
const q = ref('')
const materials = ref<Record<string, unknown>[]>([])
const materialsTotal = ref(0)
const page = ref(1)
const size = 20

const records = ref<Record<string, unknown>[]>([])
const recordsTotal = ref(0)
const recordPage = ref(1)

const readDlg = reactive({ visible: false, title: '', text: '', docId: 0 })
const learnForm = reactive({ durationMinutes: 30, progressPct: 100, note: '' })

const reviewDlg = reactive({ visible: false, id: 0, action: 'confirm' as 'confirm' | 'reject', confirmedHours: 1, note: '' })
const aiDlg = reactive({ visible: false, docId: 0, visibility: 'role', visibleRoles: [] as string[], title: '' })
const roleOpts = ref<{ label: string; value: string }[]>([])

const matColumns: ListColumn[] = [
  { prop: 'title', labelKey: `${NS}.materialTitle`, minWidth: 220 },
  { prop: 'ext', labelKey: `${NS}.format`, width: 90 },
  { prop: 'size', labelKey: `${NS}.size`, width: 100 },
  { prop: 'ownerName', labelKey: `${NS}.owner`, width: 120 },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 170 },
]

const recColumns: ListColumn[] = [
  { prop: 'userName', labelKey: `${NS}.user`, width: 110 },
  { prop: 'resourceTitle', labelKey: `${NS}.materialTitle`, minWidth: 200, showOverflowTooltip: true },
  { prop: 'learnDate', labelKey: `${NS}.learnDate`, width: 120 },
  { prop: 'durationMinutes', labelKey: `${NS}.duration`, width: 100 },
  { prop: 'progressPct', labelKey: `${NS}.progress`, width: 90 },
  { prop: 'confirmedHours', labelKey: `${NS}.confirmedHours`, width: 100 },
  { prop: 'status', labelKey: 'common.form.status', width: 100, slot: 'status' },
  { prop: 'note', labelKey: `${NS}.note`, minWidth: 160, showOverflowTooltip: true },
]

async function loadMaterials() {
  loading.value = true
  try {
    const d = await getLearningMaterials({ q: q.value || undefined, page: page.value, size })
    materials.value = d.items
    materialsTotal.value = d.total
  } catch {
    materials.value = []
  } finally {
    loading.value = false
  }
}

async function loadRecords() {
  loading.value = true
  try {
    const d = await getLearningRecords({ page: recordPage.value, size: 20 })
    records.value = d.items
    recordsTotal.value = d.total
  } catch {
    records.value = []
  } finally {
    loading.value = false
  }
}

async function openRead(m: Record<string, unknown>) {
  const docId = Number(m.id)
  readDlg.docId = docId
  readDlg.title = String(m.title || '')
  readDlg.text = ''
  learnForm.durationMinutes = 30
  learnForm.progressPct = 100
  learnForm.note = ''
  readDlg.visible = true
  try {
    const res = await getLearningPreview(docId)
    const rawText = String(res.text || '')
    if (rawText) {
      readDlg.text = rawText
    } else if (res.html) {
      const doc = new DOMParser().parseFromString(String(res.html), 'text/html')
      readDlg.text = (doc.body.textContent || '').replace(/\s+/g, ' ').trim()
    } else {
      readDlg.text = String(res.message || t(`${NS}.noPreviewText`))
    }
  } catch {
    /* http notified */
  }
}

async function submitLearn() {
  try {
    await createLearningRecord({
      resourceId: readDlg.docId,
      durationMinutes: learnForm.durationMinutes,
      progressPct: learnForm.progressPct,
      note: learnForm.note,
    })
    ElMessage.success(t(`${NS}.learnSubmitted`))
    readDlg.visible = false
    void loadRecords()
  } catch {
    /* http notified */
  }
}

function openReview(r: Record<string, unknown>, action: 'confirm' | 'reject') {
  reviewDlg.id = Number(r.id)
  reviewDlg.action = action
  reviewDlg.confirmedHours = Math.max(0.5, Number(r.durationMinutes || 60) / 60)
  reviewDlg.note = ''
  reviewDlg.visible = true
}

async function submitReview() {
  try {
    await reviewLearningRecord(reviewDlg.id, {
      action: reviewDlg.action,
      confirmedHours: reviewDlg.action === 'confirm' ? reviewDlg.confirmedHours : undefined,
      note: reviewDlg.note || undefined,
    })
    ElMessage.success(t('common.message.operationSuccess'))
    reviewDlg.visible = false
    await loadRecords()
  } catch {
    /* http notified */
  }
}

async function openAiSync(m: Record<string, unknown>) {
  aiDlg.docId = Number(m.id)
  aiDlg.title = String(m.title || '')
  aiDlg.visibility = 'role'
  aiDlg.visibleRoles = []
  if (!roleOpts.value.length) {
    try {
      const res = await listRoles({ page: 1, size: 100 })
      roleOpts.value = (res.items || []).map((r) => ({ label: r.name || r.code, value: r.code }))
    } catch {
      roleOpts.value = []
    }
  }
  aiDlg.visible = true
}

async function submitAiSync() {
  try {
    const res = await syncLearningToAi({
      documentId: aiDlg.docId,
      visibility: aiDlg.visibility,
      visibleRoles: aiDlg.visibleRoles,
    })
    ElMessage.success(t(`${NS}.aiSyncOk`, { vis: res.visibility, roles: res.visibleRoles || '-' }))
    aiDlg.visible = false
  } catch {
    /* http notified */
  }
}

onMounted(() => {
  void loadMaterials()
  void loadRecords()
})
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t(`${NS}.pageTitle`)" />
    <div class="bs-page-card">
      <el-tabs v-model="tab">
        <el-tab-pane :label="t(`${NS}.tabMaterials`)" name="materials">
          <div class="bar">
            <el-input v-model="q" :placeholder="t(`${NS}.searchPlaceholder`)" clearable style="width: 260px" @keyup.enter="page = 1; loadMaterials()" />
            <el-button type="primary" @click="page = 1; loadMaterials()">{{ t('common.action.search') }}</el-button>
          </div>
          <ListTable :columns="matColumns" :data="materials" :loading="loading" :total="materialsTotal" :page="page" :size="size" row-key="id" @update:page="(p: number) => { page = p; loadMaterials() }">
            <template #title="{ row }">
              <el-button link type="primary" @click="openRead(row)">{{ row.title }}</el-button>
            </template>
            <template #extraColumns>
              <el-table-column :label="t('common.action.operate')" width="180" fixed="right">
                <template #default="{ row }">
                  <el-button link type="primary" size="small" @click="openRead(row)">{{ t(`${NS}.readBtn`) }}</el-button>
                  <el-button v-if="canSyncAi" link type="warning" size="small" @click="openAiSync(row)">
                    {{ t(`${NS}.syncAi`) }}
                  </el-button>
                </template>
              </el-table-column>
            </template>
          </ListTable>
        </el-tab-pane>

        <el-tab-pane :label="canReview ? t(`${NS}.tabReview`) : t(`${NS}.tabMine`)" name="records">
          <ListTable :columns="recColumns" :data="records" :loading="loading" :total="recordsTotal" :page="recordPage" :size="20" row-key="id" @update:page="(p: number) => { recordPage = p; loadRecords() }">
            <template #status="{ row }">
              <el-tag size="small" :type="row.status === 'confirmed' ? 'success' : row.status === 'rejected' ? 'danger' : 'info'">
                {{ t(`${NS}.statusMap.${row.status}`) }}
              </el-tag>
            </template>
            <template v-if="canReview" #extraColumns>
              <el-table-column :label="t('common.action.operate')" width="170" fixed="right">
                <template #default="{ row }">
                  <template v-if="row.status === 'draft'">
                    <el-button link type="primary" size="small" @click="openReview(row, 'confirm')">{{ t(`${NS}.confirmBtn`) }}</el-button>
                    <el-button link type="danger" size="small" @click="openReview(row, 'reject')">{{ t(`${NS}.rejectBtn`) }}</el-button>
                  </template>
                </template>
              </el-table-column>
            </template>
          </ListTable>
        </el-tab-pane>
      </el-tabs>
    </div>

    <el-drawer v-model="readDlg.visible" :title="readDlg.title" size="var(--bs-layout-drawer-md)">
      <div class="preview-box">{{ readDlg.text }}</div>
      <el-divider />
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.duration`)">
          <el-input-number v-model="learnForm.durationMinutes" :min="1" :max="1440" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.progress`)">
          <el-input-number v-model="learnForm.progressPct" :min="0" :max="100" :precision="0" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.note`)">
          <el-input v-model="learnForm.note" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
        <el-button type="primary" @click="submitLearn">{{ t(`${NS}.submitLearn`) }}</el-button>
      </el-form>
    </el-drawer>

    <el-dialog v-model="reviewDlg.visible" :title="reviewDlg.action === 'confirm' ? t(`${NS}.confirmBtn`) : t(`${NS}.rejectBtn`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item v-if="reviewDlg.action === 'confirm'" :label="t(`${NS}.confirmedHours`)">
          <el-input-number v-model="reviewDlg.confirmedHours" :min="0.5" :max="100" :precision="1" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.note`)"><el-input v-model="reviewDlg.note" type="textarea" :rows="2" /></el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="reviewDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitReview">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="aiDlg.visible" :title="t(`${NS}.syncAiTitle`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-alert :title="t(`${NS}.aiSyncTip`)" type="warning" :closable="false" class="ai-tip" />
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.aiVisibility`)">
          <el-radio-group v-model="aiDlg.visibility">
            <el-radio value="role">{{ t(`${NS}.visRole`) }}</el-radio>
            <el-radio value="creator">{{ t(`${NS}.visCreator`) }}</el-radio>
          </el-radio-group>
        </el-form-item>
        <el-form-item v-if="aiDlg.visibility === 'role'" :label="t(`${NS}.visibleRoles`)">
          <el-select v-model="aiDlg.visibleRoles" multiple filterable style="width: 100%">
            <el-option v-for="o in roleOpts" :key="o.value" :label="o.label" :value="o.value" />
          </el-select>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="aiDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitAiSync">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.bar {
  display: flex;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.preview-box {
  white-space: pre-wrap;
  line-height: 1.7;
  font-size: var(--bs-typography-font-size-md);
  color: var(--bs-color-fg-default);
}

.ai-tip {
  margin-bottom: var(--bs-space-3);
}
</style>
