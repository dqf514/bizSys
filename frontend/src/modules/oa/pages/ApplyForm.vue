<script setup lang="ts">
/** OA 新申请：模板目录（按分类分组卡片）→ 全屏弹窗动态表单发起，本地草稿自动保存。 */
import { computed, onBeforeUnmount, onMounted, ref, resolveComponent, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import { ElIcon } from 'element-plus'
import ListPage from '@/components/list/ListPage.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { aiPrefillOaForm, applyOa, deleteOaDraft, getOaInstance, listOaCatalog, saveOaDraft, submitOaDraft } from '@/api/oa'
import { previewFlow } from '@/api/approval'
import type { FlowPreviewNode } from '@/api/types'
import { useDict } from '@/composables/useDict'
import { useAiCapabilities } from '@/composables/useAiCapabilities'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { useAuthStore } from '@/stores/auth'
import type { OaCatalogGroup, OaForm } from '@/api/types'

defineOptions({ name: 'ApplyForm' })

const { t } = useI18n()
/** F5：OA 审批流程总开关（关闭时只留「保存草稿」，否则点下去撞 70006） */
const { flowEnabled } = useFlowCapability()
const route = useRoute()
const router = useRouter()
const auth = useAuthStore()
const { options: dictOptions } = useDict()

const groups = ref<OaCatalogGroup[]>([])
const loading = ref(false)
const categoryLabels = ref<Record<string, string>>({})

function cardDescription(f: OaForm): string {
  const raw = (f.description || '').trim()
  if (!raw || /^\u4f01\u4e1a\u5fae\u4fe1\u6a21\u677f.*\u79fb\u690d\uff08\u6a21\u677fID\s*\d*\uff09$/.test(raw)) return t('oa.catalog.cardFallback')
  return raw
}

async function load() {
  loading.value = true
  try {
    groups.value = await listOaCatalog()
    const opts = await dictOptions('oa_category')
    categoryLabels.value = Object.fromEntries(opts.map((o) => [o.value, o.label]))
  } catch {
    groups.value = []
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load().then(() => {
    // 工作台「OA 快捷发起」深链：?form=<key> 直接打开发起弹窗
    const key = String(route.query.form || '')
    if (key) {
      const target = groups.value.flatMap((g) => g.forms ?? []).find((f) => f.key === key)
      if (target) openApply(target)
      return
    }
    // 「我的申请 → 继续填写」深链：?draftId=<id> 回显服务端草稿（FB202612150008 #8③）
    const draftId = Number(route.query.draftId || 0)
    if (draftId) void openDraft(draftId)
  })
})

/** 按草稿 id 回显：草稿行里有 formId，目录里找同模板打开并灌入已存数据 */
async function openDraft(draftId: number) {
  try {
    const detail = await getOaInstance(draftId)
    if (detail.status !== 'draft') {
      ElMessage.warning(t('oa.form.draftUnavailable'))
      return
    }
    let target = groups.value.flatMap((g) => g.forms ?? []).find((f) => f.id === detail.formId)
    if (!target) {
      // 老数据老办法：草稿绑定的旧模板版本已被新版顶替停用，按草稿快照结构继续编辑提交
      const snap = detail.schema
      if (snap?.fields?.length && detail.formId) {
        target = {
          id: detail.formId,
          key: detail.formKey,
          name: detail.formName,
          formVersion: detail.formVersion,
          status: 'disabled',
          category: detail.category || 'other',
          icon: 'Document',
          sort: 0,
          description: '',
          flowDefinitionId: null,
          fields: snap.fields,
          sections: snap.sections ?? [],
          print: snap.print,
          scope: null,
          flowDefinitionCode: '',
        } as unknown as OaForm
      }
    }
    if (!target) {
      ElMessage.warning(t('oa.form.draftUnavailable'))
      return
    }
    openApply(target)
    formData.value = (detail.formData as Record<string, unknown>) ?? {}
    serverDraftId.value = draftId
  } catch {
    ElMessage.warning(t('oa.form.draftUnavailable'))
  }
}

function categoryLabel(c: string) {
  return categoryLabels.value[c] || t('oa.catalog.uncategorized')
}

function iconOf(name: string) {
  if (!name) return null
  const comp = resolveComponent(name)
  return comp ? (comp as never) : null
}

/* ---------- 发起弹窗 ---------- */
const dialogVisible = ref(false)
const currentForm = ref<OaForm | null>(null)
const formData = ref<Record<string, unknown>>({})
const rendererRef = ref<InstanceType<typeof FormRenderer> | null>(null)
const submitting = ref(false)
/** 服务端草稿行 id（FB202612150008 #8③）：null = 尚未落过服务端草稿 */
const serverDraftId = ref<number | null>(null)

/* ---------- 本地草稿自动保存 ---------- */
const savedAt = ref('')
let saveTimer: ReturnType<typeof setTimeout> | null = null

const draftKey = computed(() =>
  currentForm.value ? `oa.draft.${auth.user?.id ?? 'anon'}.${currentForm.value.key}` : '',
)

// 默认值（checkbox/daterange 等数组型浅拷贝防串改）
function defaultData(form: OaForm): Record<string, unknown> {
  const data: Record<string, unknown> = {}
  for (const f of form.fields ?? []) {
    if (f.key && f.defaultValue !== undefined && f.defaultValue !== null && f.defaultValue !== '') {
      data[f.key] = Array.isArray(f.defaultValue) ? [...f.defaultValue] : f.defaultValue
    }
  }
  return data
}

function hhmmss(d: Date) {
  const p = (n: number) => String(n).padStart(2, '0')
  return `${p(d.getHours())}:${p(d.getMinutes())}:${p(d.getSeconds())}`
}

function persistDraft() {
  if (!draftKey.value) return
  try {
    localStorage.setItem(draftKey.value, JSON.stringify({ data: formData.value, savedAt: Date.now() }))
    savedAt.value = hhmmss(new Date())
  } catch {
    /* storage 不可用（隐私模式等）时静默跳过 */
  }
}

watch(
  formData,
  () => {
    if (!dialogVisible.value || !currentForm.value) return
    if (saveTimer) clearTimeout(saveTimer)
    saveTimer = setTimeout(persistDraft, 1500)
  },
  { deep: true },
)

function clearDraft() {
  if (draftKey.value) localStorage.removeItem(draftKey.value)
  savedAt.value = ''
}

onBeforeUnmount(() => {
  if (saveTimer) clearTimeout(saveTimer)
})

function openApply(form: OaForm) {
  currentForm.value = form
  savedAt.value = ''
  serverDraftId.value = null
  prefilledLabels.value = []
  const key = `oa.draft.${auth.user?.id ?? 'anon'}.${form.key}`
  let restored = false
  try {
    const raw = localStorage.getItem(key)
    if (raw) {
      const draft = JSON.parse(raw) as { data?: Record<string, unknown>; savedAt?: number }
      if (draft.data && Object.keys(draft.data).length) {
        formData.value = draft.data
        savedAt.value = draft.savedAt ? hhmmss(new Date(draft.savedAt)) : ''
        restored = true
      }
    }
  } catch {
    /* 草稿损坏时按新单处理 */
  }
  if (!restored) formData.value = defaultData(form)
  dialogVisible.value = true
  if (restored) ElMessage.info(t('oa.form.draftRestored'))
}

// 清空重填：二次确认后恢复默认值并删除本地草稿（有服务端草稿则一并删除）
async function resetForm() {
  try {
    await ElMessageBox.confirm(t('oa.form.clearConfirm'), {
      type: 'warning',
      confirmButtonText: t('common.action.confirm'),
      cancelButtonText: t('common.action.cancel'),
    })
  } catch {
    return
  }
  if (!currentForm.value) return
  clearDraft()
  if (serverDraftId.value) {
    const id = serverDraftId.value
    serverDraftId.value = null
    deleteOaDraft(id).catch(() => {
      /* 尽力而为：删不掉也不阻塞清空重填，可在「我的申请」里删 */
    })
  }
  prefilledLabels.value = []
  formData.value = defaultData(currentForm.value)
}

/** 保存草稿：本地缓存立写 + **服务端草稿落库**（换设备 / 清缓存不丢），不发起审批 */
const draftSaving = ref(false)

async function saveDraft() {
  if (!currentForm.value || draftSaving.value) return
  draftSaving.value = true
  persistDraft()
  try {
    const saved = await saveOaDraft({
      formId: currentForm.value.id,
      data: formData.value,
      id: serverDraftId.value,
    })
    serverDraftId.value = saved.id
    ElMessage.success(t('oa.form.draftSaved'))
    dialogVisible.value = false
  } catch {
    /* http notifies；本地缓存已写，草稿不丢 */
  } finally {
    draftSaving.value = false
  }
}

async function submit() {
  const ok = await rendererRef.value?.validate()
  if (!ok) {
    ElMessage.warning(t('oa.form.fillRequired'))
    return
  }
  if (!currentForm.value) return
  submitting.value = true
  try {
    if (serverDraftId.value) {
      // 已有服务端草稿：先把最新数据存回去，再原地转正提交（不另开新单）
      await saveOaDraft({
        formId: currentForm.value.id,
        data: formData.value,
        id: serverDraftId.value,
      })
      await submitOaDraft(serverDraftId.value)
    } else {
      await applyOa(currentForm.value.id, formData.value)
    }
    clearDraft()
    serverDraftId.value = null
    ElMessage.success(t('oa.form.submitSuccess'))
    dialogVisible.value = false
    router.push('/oa/my')
  } catch {
    /* http notifies */
  } finally {
    submitting.value = false
  }
}

/* ---------- 审批链预览（FB202612150018 #18①） ---------- */
const previewVisible = ref(false)
const previewLoading = ref(false)
const previewNodes = ref<FlowPreviewNode[]>([])

async function openFlowPreview() {
  if (!currentForm.value?.flowDefinitionCode) return
  previewVisible.value = true
  previewLoading.value = true
  previewNodes.value = []
  try {
    // 只传流程变量（exposeVariable 字段）供条件分支推算；其余字段不参与路由
    const vars: Record<string, unknown> = {}
    for (const f of currentForm.value.fields ?? []) {
      if (f.exposeVariable && f.key && formData.value[f.key] !== undefined) {
        vars[f.key] = formData.value[f.key]
      }
    }
    const data = await previewFlow(currentForm.value.flowDefinitionCode, vars)
    previewNodes.value = data.route ?? []
  } catch {
    previewNodes.value = []
  } finally {
    previewLoading.value = false
  }
}

function nodeTypeTag(n: FlowPreviewNode): string {
  if (n.nodeType === 'cc') return t('oa.form.nodeCc')
  if (n.nodeType === 'condition') return t('oa.form.nodeCondition')
  if (n.nodeType === 'executor') return t('oa.form.nodeExecutor')
  if (n.signMode === 'and') return t('oa.form.signAnd')
  if (n.signMode === 'sequential') return t('oa.form.signSeq')
  return t('oa.form.signOr')
}

// --- AI 表单预填（按本人历史申请生成草稿，人工确认后随正常发起提交） ---

const aiCaps = useAiCapabilities()
const prefillOn = computed(() => aiCaps.featureOn('oa_prefill'))
const prefillLoading = ref(false)
const prefilledLabels = ref<string[]>([])

async function runPrefill() {
  if (!currentForm.value) return
  prefillLoading.value = true
  try {
    const r = await aiPrefillOaForm(currentForm.value.id)
    if (!r.filledKeys.length) {
      ElMessage.info(t('oa.form.aiPrefillEmpty'))
      return
    }
    formData.value = { ...formData.value, ...r.data }
    const labelOf = (k: string) => currentForm.value?.fields?.find((f) => f.key === k)?.label || k
    prefilledLabels.value = r.filledKeys.map(labelOf)
    ElMessage.success(t('oa.form.aiPrefillDone'))
  } catch {
    /* http notifies */
  } finally {
    prefillLoading.value = false
  }
}

onMounted(() => void aiCaps.ensureLoaded())
</script>

<template>
  <ListPage :title="t('oa.catalog.title')" :loading="loading">
    <template #actions>
      <el-button @click="load()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <div v-if="groups.length" class="catalog">
      <div v-for="g in groups" :key="g.category || '_'" class="catalog-group">
        <div class="group-title">{{ categoryLabel(g.category) }}</div>
        <div class="card-grid">
          <button v-for="f in g.forms" :key="f.id" type="button" class="form-card" @click="openApply(f)">
            <div class="card-icon">
              <el-icon :size="22"><component :is="iconOf(f.icon) || 'Document'" /></el-icon>
            </div>
            <div class="card-body">
              <div class="card-name">{{ f.name }}</div>
              <div class="card-desc">{{ cardDescription(f) }}</div>
            </div>
            <span class="form-card-action">{{ t('oa.catalog.apply') }}</span>
          </button>
        </div>
      </div>
    </div>
    <el-empty v-else-if="!loading" :description="t('oa.catalog.empty')" />
  </ListPage>

  <el-dialog
    v-model="dialogVisible"
    fullscreen
    append-to-body
    class="oa-apply-dialog"
    :show-close="false"
  >
    <template #header>
      <PageHeader :title="currentForm?.name">
        <template #actions>
          <el-button @click="dialogVisible = false">{{ t('common.action.cancel') }}</el-button>
          <!-- FB202612150018 #18①：绑定流程的表单可预览审批链（未绑定 = 直通，无预览意义） -->
          <el-button v-if="currentForm?.flowDefinitionCode" :loading="previewLoading" @click="openFlowPreview">
            {{ t('oa.form.flowPreview') }}
          </el-button>
          <el-button :loading="draftSaving" @click="saveDraft">{{ t('common.action.saveDraft') }}</el-button>
          <el-button v-if="flowEnabled('oa')" type="primary" :loading="submitting" @click="submit">
            {{ t('common.action.submitApproval') }}
          </el-button>
        </template>
      </PageHeader>
    </template>
    <div class="apply-body bs-page bs-page--scroll">
      <div class="apply-content bs-page-card">
        <el-alert
          v-if="currentForm && !currentForm.flowDefinitionId"
          type="info"
          :title="t('oa.form.directPassTip')"
          :closable="false"
          class="direct-tip"
        />
        <el-alert
          v-if="prefilledLabels.length"
          type="warning"
          :title="t('oa.form.aiPrefillNote', { fields: prefilledLabels.join(t('common.format.listSep')) })"
          :closable="false"
          class="direct-tip"
        />
        <FormRenderer
          v-if="dialogVisible && currentForm"
          ref="rendererRef"
          v-model="formData"
          :fields="currentForm.fields ?? []"
          :sections="currentForm.sections ?? []"
        />
      </div>
    </div>
    <template #footer>
      <div class="dialog-footer">
        <div class="footer-left">
          <el-button class="clear-btn" @click="resetForm">{{ t('oa.form.clearDraft') }}</el-button>
          <el-button
            v-if="prefillOn"
            plain
            :loading="prefillLoading"
            class="ai-prefill-btn"
            @click="runPrefill"
          >
            {{ t('oa.form.aiPrefill') }}
          </el-button>
        </div>
        <span v-if="savedAt" class="saved-at">{{ t('oa.form.autoSaved', { time: savedAt }) }}</span>
      </div>
    </template>
  </el-dialog>

  <!-- 审批链预览（FB202612150018 #18①）：按当前已填的流程变量实时推算 -->
  <el-dialog
    v-model="previewVisible"
    :title="t('oa.form.flowPreviewTitle')"
    width="var(--bs-layout-dialog-sm)"
    append-to-body
  >
    <div v-loading="previewLoading" class="preview-body">
      <el-empty
        v-if="!previewLoading && !previewNodes.length"
        :description="t('oa.form.flowPreviewEmpty')"
        :image-size="60"
      />
      <template v-else>
        <div v-for="n in previewNodes" :key="`${n.seq}-${n.nodeName}`" class="preview-node">
          <span class="preview-seq">{{ n.seq }}</span>
          <span class="preview-name">{{ n.nodeName }}</span>
          <el-tag size="small" effect="plain" :type="n.nodeType === 'approval' ? 'primary' : 'info'">
            {{ nodeTypeTag(n) }}
          </el-tag>
        </div>
        <div class="preview-note">{{ t('oa.form.flowPreviewNote') }}</div>
      </template>
    </div>
    <template #footer>
      <el-button @click="previewVisible = false">{{ t('common.action.close') }}</el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.catalog {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-4);
  padding: 0;
  overflow: auto;
}

.group-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  margin-bottom: var(--bs-space-2);
}

.card-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(300px, 1fr));
  gap: var(--bs-space-3);
}

.form-card {
  display: flex;
  align-items: center;
  gap: var(--bs-space-3);
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  text-align: left;
  transition: border-color var(--bs-motion-fast) var(--bs-motion-curve), box-shadow var(--bs-motion-fast) var(--bs-motion-curve);
}

.form-card:hover {
  border-color: var(--bs-color-primary);
  box-shadow: var(--bs-shadow-elevation2);
}

.form-card-action {
  flex: none;
  padding: var(--bs-space-1) var(--bs-space-3);
  border: 1px solid var(--bs-color-primary);
  border-radius: var(--bs-radius-sm);
  color: var(--bs-color-primary);
  font-size: var(--bs-typography-font-size-sm);
}

.card-icon {
  display: flex;
  align-items: center;
  justify-content: center;
  width: 40px;
  height: 40px;
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-primary);
  flex-shrink: 0;
}

.card-body {
  flex: 1;
  min-width: 0;
}

.card-name {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.card-desc {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  display: -webkit-box;
  -webkit-line-clamp: 2;
  -webkit-box-orient: vertical;
  overflow: hidden;
}

.apply-body {
  width: 100%;
}

.apply-content {
  width: 100%;
}

.saved-at {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

/* 审批链预览（FB202612150018 #18①） */
.preview-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  min-height: 96px;
}

.preview-node {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.preview-seq {
  flex: none;
  width: 22px;
  height: 22px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  display: inline-flex;
  align-items: center;
  justify-content: center;
}

.preview-name {
  flex: 1;
  min-width: 0;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
}

.preview-note {
  margin-top: var(--bs-space-2);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.direct-tip {
  margin-bottom: var(--bs-space-3);
}

.dialog-footer {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.footer-left {
  display: flex;
  gap: var(--bs-space-2);
}
</style>

<style>
.oa-apply-dialog.is-fullscreen {
  display: flex;
  flex-direction: column;
}

.oa-apply-dialog .el-dialog__header {
  margin: 0;
  padding: var(--bs-layout-content-padding);
  border-bottom: 1px solid var(--bs-color-border-subtle);
}

.oa-apply-dialog .el-dialog__body {
  flex: 1;
  min-height: 0;
  overflow: hidden;
  padding: 0;
}

.oa-apply-dialog .el-dialog__footer {
  border-top: 1px solid var(--bs-color-border-subtle);
}

@media (max-width: 767px) {
  .oa-apply-dialog .bs-page-header,
  .oa-apply-dialog .bs-page-actions,
  .oa-apply-dialog .dialog-footer,
  .oa-apply-dialog .footer-left {
    flex-wrap: wrap;
  }

  .oa-apply-dialog .bs-page-actions {
    width: 100%;
  }
}
</style>
