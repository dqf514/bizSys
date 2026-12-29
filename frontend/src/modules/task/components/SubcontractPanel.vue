<script setup lang="ts">
import { computed, onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { download } from '@/api/http'
import { request } from '@/api/http'
import { customerOptions } from '@/api/crm'

defineOptions({ name: 'SubcontractPanel' })

interface SampleOpt {
  id?: number
  sampleNo?: string
  name?: string
  inStock?: string
}

const props = withDefaults(defineProps<{ taskId: number; samples?: SampleOpt[] }>(), {
  samples: () => [],
})

const { t } = useI18n()
const NS = 'task.task.subcontract'

const loading = ref(false)
const info = ref<Record<string, unknown> | null>(null)
const supplierOpts = ref<{ label: string; value: number }[]>([])

const cfg = reactive({
  subcontractSupplierId: undefined as number | undefined,
  subcontractAgreementNo: '',
  subcontractScopeConfirmed: false,
})

const consent = reactive({
  clientConsentStatus: 'pending',
  clientConsentBy: '',
  note: '',
})

const confirmDlg = reactive({ visible: false, overrideNote: '' })
const resultForm = reactive({ resultStatus: 'accepted', note: '' })
const sampleOut = reactive({ ids: [] as number[], note: '' })
const fileInputRef = ref<HTMLInputElement | null>(null)

const missing = computed(() => (Array.isArray(info.value?.missing) ? (info.value?.missing as string[]) : []))

async function load() {
  if (!props.taskId) return
  loading.value = true
  try {
    info.value = await request<Record<string, unknown>>({
      url: `/task/tasks/${props.taskId}/subcontract`,
      method: 'get',
    })
    cfg.subcontractSupplierId = Number(info.value.subcontractSupplierId || 0) || undefined
    cfg.subcontractAgreementNo = String(info.value.subcontractAgreementNo || '')
    cfg.subcontractScopeConfirmed = Boolean(info.value.subcontractScopeConfirmed)
    consent.clientConsentStatus = String(info.value.clientConsentStatus || 'pending')
    consent.clientConsentBy = String(info.value.clientConsentBy || '')
  } catch {
    info.value = null
  } finally {
    loading.value = false
  }
}

async function searchSuppliers(q: string) {
  try {
    const list = await customerOptions(q, 30, 'supplier')
    supplierOpts.value = (list || []).map((x) => ({
      label: String(x.label || x.id || ''),
      value: Number(x.id || 0),
    }))
  } catch {
    supplierOpts.value = []
  }
}

async function saveConfig() {
  loading.value = true
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract`,
      method: 'put',
      data: { ...cfg },
    })
    ElMessage.success(t('common.message.saveSuccess'))
    await load()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

function openUploadConsent() {
  fileInputRef.value?.click()
}

async function onConsentFile(ev: Event) {
  const input = ev.target as HTMLInputElement
  const f = input.files?.[0]
  if (!f) return
  const fd = new FormData()
  fd.append('file', f)
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract/consent-attachment`,
      method: 'post',
      data: fd,
      headers: { 'Content-Type': 'multipart/form-data' },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notified */
  } finally {
    input.value = ''
  }
}

function downloadConsent(attId: number, name: string) {
  return download(
    { url: `/task/tasks/${props.taskId}/subcontract/consent-attachment/${attId}/download`, method: 'get' },
    name || 'consent.pdf',
  )
}

async function saveConsent() {
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract/consent`,
      method: 'post',
      data: { ...consent },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notified */
  }
}

function openConfirmDlg() {
  confirmDlg.overrideNote = ''
  confirmDlg.visible = true
}

async function submitConfirm() {
  loading.value = true
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract/confirm`,
      method: 'post',
      data: { overrideNote: confirmDlg.overrideNote },
    })
    confirmDlg.visible = false
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function saveResult() {
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract/result`,
      method: 'post',
      data: { ...resultForm },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notified */
  }
}

async function submitSampleOut() {
  if (!sampleOut.ids.length) {
    ElMessage.warning(t(`${NS}.selectSampleTip`))
    return
  }
  try {
    await request({
      url: `/task/tasks/${props.taskId}/subcontract/sample-out`,
      method: 'post',
      data: { sampleIds: sampleOut.ids, note: sampleOut.note },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    sampleOut.ids = []
    await load()
  } catch {
    /* http notified */
  }
}

onMounted(() => {
  void load()
  void searchSuppliers('')
})
</script>

<template>
  <div v-loading="loading" class="sub-panel">
    <el-alert
      v-if="missing.length"
      type="warning"
      :closable="false"
      class="sub-alert"
      :title="t(`${NS}.missingTitle`)"
      :description="missing.join('; ')"
    />

    <div class="sub-grid">
      <section class="sub-box">
        <h4>{{ t(`${NS}.cfgTitle`) }}</h4>
        <el-form label-position="top">
          <el-form-item :label="t(`${NS}.supplier`)" required>
            <el-select
              v-model="cfg.subcontractSupplierId"
              filterable
              remote
              clearable
              :remote-method="searchSuppliers"
              style="width: 100%"
            >
              <el-option v-for="o in supplierOpts" :key="o.value" :label="o.label" :value="o.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="t(`${NS}.agreementNo`)">
            <el-input v-model="cfg.subcontractAgreementNo" maxlength="64" />
          </el-form-item>
          <el-form-item>
            <el-checkbox v-model="cfg.subcontractScopeConfirmed">{{ t(`${NS}.scopeConfirmed`) }}</el-checkbox>
          </el-form-item>
          <el-button v-permission="'task:subcontract:edit'" type="primary" size="small" @click="saveConfig">
            {{ t(`${NS}.saveCfg`) }}
          </el-button>
        </el-form>
      </section>

      <section class="sub-box">
        <h4>{{ t(`${NS}.consentTitle`) }}</h4>
        <div class="consent-files">
          <el-button v-permission="'task:subcontract:consent'" size="small" plain @click="openUploadConsent">
            {{ t(`${NS}.uploadConsent`) }}
          </el-button>
          <input ref="fileInputRef" type="file" style="display: none" @change="onConsentFile" />
          <div v-for="a in (info?.consentAttachments as Record<string, unknown>[] || [])" :key="String(a.id)" class="consent-file-row">
            <el-button link type="primary" size="small" @click="downloadConsent(Number(a.id), String(a.name || ''))">
              {{ a.name }}
            </el-button>
          </div>
        </div>
        <el-form label-position="top">
          <el-form-item :label="t(`${NS}.consentStatus`)">
            <el-select v-model="consent.clientConsentStatus" style="width: 100%">
              <el-option v-for="s in ['pending', 'consented', 'rejected', 'not_required']" :key="s" :label="t(`${NS}.consentMap.${s}`)" :value="s" />
            </el-select>
          </el-form-item>
          <el-form-item :label="t(`${NS}.consentBy`)">
            <el-input v-model="consent.clientConsentBy" maxlength="120" />
          </el-form-item>
          <el-form-item :label="t(`${NS}.noteLabel`)">
            <el-input v-model="consent.note" type="textarea" :rows="2" maxlength="400" />
          </el-form-item>
          <el-button v-permission="'task:subcontract:consent'" type="primary" size="small" plain @click="saveConsent">
            {{ t(`${NS}.saveConsent`) }}
          </el-button>
        </el-form>
      </section>

      <section class="sub-box">
        <h4>{{ t(`${NS}.execTitle`) }}</h4>
        <p class="sub-status">
          {{ t(`${NS}.resultStatus`) }}: <b>{{ info?.subcontractResultStatus || '-' }}</b>
        </p>
        <div class="exec-btns">
          <el-button v-permission="'task:subcontract:edit'" type="warning" plain size="small" @click="openConfirmDlg">
            {{ t(`${NS}.confirmBtn`) }}
          </el-button>
        </div>
        <el-form label-position="top" class="result-form">
          <el-form-item :label="t(`${NS}.resultLabel`)">
            <el-select v-model="resultForm.resultStatus" style="width: 100%">
              <el-option label="received" value="received" />
              <el-option label="accepted" value="accepted" />
              <el-option label="rejected" value="rejected" />
            </el-select>
          </el-form-item>
          <el-form-item :label="t(`${NS}.resultNote`)" required>
            <el-input v-model="resultForm.note" type="textarea" :rows="2" />
          </el-form-item>
          <el-button v-permission="'task:subcontract:edit'" type="primary" size="small" @click="saveResult">
            {{ t(`${NS}.saveResult`) }}
          </el-button>
        </el-form>
      </section>

      <section class="sub-box">
        <h4>{{ t(`${NS}.sampleOutTitle`) }}</h4>
        <el-select v-model="sampleOut.ids" multiple collapse-tags style="width: 100%" :placeholder="t(`${NS}.selectSampleTip`)">
          <el-option
            v-for="s in samples"
            :key="s.id"
            :label="`${s.sampleNo || s.id} ${s.name || ''}`"
            :value="s.id"
          />
        </el-select>
        <el-input v-model="sampleOut.note" :placeholder="t(`${NS}.sampleOutNote`)" class="sample-note" maxlength="200" />
        <el-button v-permission="'task:subcontract:edit'" size="small" plain @click="submitSampleOut">
          {{ t(`${NS}.sampleOutBtn`) }}
        </el-button>
      </section>
    </div>

    <el-dialog v-model="confirmDlg.visible" :title="t(`${NS}.confirmBtn`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-alert v-if="missing.length" :title="missing.join('; ')" type="warning" :closable="false" class="sub-alert" />
      <p v-else class="ok-tip">{{ t(`${NS}.allMetTip`) }}</p>
      <el-input
        v-if="missing.length"
        v-model="confirmDlg.overrideNote"
        type="textarea"
        :rows="3"
        :placeholder="t(`${NS}.overrideNoteTip`)"
      />
      <template #footer>
        <el-button @click="confirmDlg.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" @click="submitConfirm">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.sub-alert {
  margin-bottom: var(--bs-space-3);
}

.sub-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: var(--bs-space-3);
}

@media (max-width: 767px) {
  .sub-grid {
    grid-template-columns: 1fr;
  }
}

.sub-box {
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
}

.sub-box h4 {
  margin: 0 0 var(--bs-space-3);
}

.consent-files {
  margin-bottom: var(--bs-space-2);
}

.consent-file-row {
  margin-top: var(--bs-space-1);
}

.exec-btns {
  margin-bottom: var(--bs-space-2);
}

.sample-note {
  margin: var(--bs-space-2) 0;
}

.ok-tip {
  color: var(--bs-color-semantic-success);
}
</style>
