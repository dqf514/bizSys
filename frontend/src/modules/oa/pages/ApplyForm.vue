<script setup lang="ts">
/** OA 新申请：模板目录 → 页内表单视图（.bs-page 体系，右栏含可折叠审批链、最近同类提交与相关入口）。 */
import { computed, nextTick, onBeforeUnmount, onMounted, ref, resolveComponent, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { ArrowDown, ArrowUp, Expand, Fold, Refresh, Search } from '@element-plus/icons-vue'
import { useI18n } from 'vue-i18n'
import { useRoute, useRouter } from 'vue-router'
import ListPage from '@/components/list/ListPage.vue'
import PageHeader from '@/components/common/PageHeader.vue'
import BackButton from '@/components/common/BackButton.vue'
import StatusTag from '@/components/common/StatusTag.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import OaInstanceDetailDrawer from '@/modules/oa/components/OaInstanceDetailDrawer.vue'
import {
  aiPrefillOaForm,
  applyOa,
  deleteOaDraft,
  getOaInstance,
  listMyOaInstances,
  listOaCatalog,
  saveOaDraft,
  submitOaDraft,
} from '@/api/oa'
import { previewFlow } from '@/api/approval'
import type { FlowPreviewNode, OaCatalogGroup, OaForm, OaInstanceItem } from '@/api/types'
import { useDict } from '@/composables/useDict'
import { useAiCapabilities } from '@/composables/useAiCapabilities'
import { useFlowCapability } from '@/composables/useFlowCapability'
import { useAuthStore } from '@/stores/auth'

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
const keyword = ref('')

const filteredGroups = computed(() => {
  const kw = keyword.value.trim().toLowerCase()
  if (!kw) return groups.value
  return groups.value
    .map((g) => ({
      ...g,
      forms: (g.forms ?? []).filter(
        (f) => f.name?.toLowerCase().includes(kw) || f.key?.toLowerCase().includes(kw),
      ),
    }))
    .filter((g) => g.forms.length > 0)
})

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
    // 工作台「OA 快捷发起」深链：?form=<key> 直接打开页内申请表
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
    openApply(target, true)
    formData.value = (detail.formData as Record<string, unknown>) ?? {}
    serverDraftId.value = draftId
    void loadFlowPreview()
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

/* ---------- 页内申请表单 ---------- */
const currentForm = ref<OaForm | null>(null)
const formData = ref<Record<string, unknown>>({})
const rendererRef = ref<InstanceType<typeof FormRenderer> | null>(null)
const submitting = ref(false)
/** 服务端草稿行 id（FB202612150008 #8③）：null = 尚未落过服务端草稿 */
const serverDraftId = ref<number | null>(null)

/* ---------- 右栏（整体 + 卡片级折叠） ---------- */
const railCollapsed = ref(false)
const chainOpen = ref(true)
const recentOpen = ref(true)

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
    if (!currentForm.value) return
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
  if (previewTimer) clearTimeout(previewTimer)
})

function openApply(form: OaForm, skipLocalDraft = false) {
  currentForm.value = form
  savedAt.value = ''
  serverDraftId.value = null
  prefilledLabels.value = []
  previewNodes.value = []
  let restored = false
  if (!skipLocalDraft) {
    const key = `oa.draft.${auth.user?.id ?? 'anon'}.${form.key}`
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
  }
  if (!restored) formData.value = defaultData(form)
  void nextTick(() => {
    void loadFlowPreview()
    void loadRecent()
  })
  if (restored) ElMessage.info(t('oa.form.draftRestored'))
}

function closeApply() {
  if (saveTimer) clearTimeout(saveTimer)
  persistDraft() /* 退出前把最后一次防抖内的填写落本地缓存，下次打开不丢 */
  currentForm.value = null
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
    currentForm.value = null
    router.push('/oa/my')
  } catch {
    /* http notifies */
  } finally {
    submitting.value = false
  }
}

/* ---------- 审批链（右栏直接展示，随条件字段防抖刷新） ---------- */
const previewLoading = ref(false)
const previewNodes = ref<FlowPreviewNode[]>([])
let previewTimer: ReturnType<typeof setTimeout> | null = null
let previewSeq = 0

const hasFlow = computed(() => Boolean(currentForm.value?.flowDefinitionCode) && flowEnabled('oa'))

const previewVars = computed<Record<string, unknown>>(() => {
  const vars: Record<string, unknown> = {}
  for (const f of currentForm.value?.fields ?? []) {
    if (f.exposeVariable && f.key && formData.value[f.key] !== undefined) {
      vars[f.key] = formData.value[f.key]
    }
  }
  return vars
})

const previewVarsKey = computed(() => JSON.stringify(previewVars.value))

watch(previewVarsKey, () => {
  if (!currentForm.value || !hasFlow.value) return
  if (previewTimer) clearTimeout(previewTimer)
  previewTimer = setTimeout(() => void loadFlowPreview(), 500)
})

async function loadFlowPreview() {
  const code = currentForm.value?.flowDefinitionCode
  if (!code || !hasFlow.value) {
    previewNodes.value = []
    return
  }
  const seq = ++previewSeq
  previewLoading.value = true
  try {
    const data = await previewFlow(code, previewVars.value)
    if (seq === previewSeq) previewNodes.value = data.route ?? []
  } catch {
    if (seq === previewSeq) previewNodes.value = []
  } finally {
    if (seq === previewSeq) previewLoading.value = false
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

/* ---------- 最近提交的同类表单 ---------- */
const recentLoading = ref(false)
const recentItems = ref<OaInstanceItem[]>([])
const detailVisible = ref(false)
const detailId = ref<number | null>(null)

async function loadRecent() {
  const form = currentForm.value
  if (!form) return
  recentLoading.value = true
  try {
    const res = await listMyOaInstances({
      page: 1,
      size: 10,
      filters: { form_key: form.key },
    })
    recentItems.value = (res.items ?? []).filter((i) => i.status !== 'draft').slice(0, 5)
  } catch {
    recentItems.value = []
  } finally {
    recentLoading.value = false
  }
}

function openRecent(row: OaInstanceItem) {
  detailId.value = row.id
  detailVisible.value = true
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
  <ListPage v-if="!currentForm" :title="t('oa.catalog.title')" :loading="loading">
    <template #actions>
      <el-button @click="load()">{{ t('common.action.refresh') }}</el-button>
    </template>

    <div class="catalog-search">
      <el-input v-model="keyword" clearable :placeholder="t('common.action.search')" style="max-width: 320px">
        <template #prefix>
          <el-icon><Search /></el-icon>
        </template>
      </el-input>
    </div>

    <div v-if="filteredGroups.length" class="catalog">
      <div v-for="g in filteredGroups" :key="g.category || '_'" class="catalog-group">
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

  <!-- 申请表单页：遵循 .bs-page--scroll + .bs-page-card 设计体系，不跳出外壳 -->
  <div v-else class="bs-page bs-page--scroll oa-apply-page">
    <div class="bs-page-card apply-header-card">
      <PageHeader :title="currentForm.name">
        <template #actions>
          <el-button
            circle
            :icon="railCollapsed ? Expand : Fold"
            :title="railCollapsed ? t('oa.form.expandRail') : t('oa.form.collapseRail')"
            :aria-label="railCollapsed ? t('oa.form.expandRail') : t('oa.form.collapseRail')"
            @click="railCollapsed = !railCollapsed"
          />
          <BackButton @click="closeApply" />
        </template>
      </PageHeader>
      <div class="apply-meta">
        <el-tag size="small" effect="plain">v{{ currentForm.formVersion }}</el-tag>
        <span class="apply-desc">{{ cardDescription(currentForm) }}</span>
        <span v-if="savedAt" class="saved-at">{{ t('oa.form.autoSaved', { time: savedAt }) }}</span>
      </div>
    </div>

    <div class="apply-columns" :class="{ 'is-rail-collapsed': railCollapsed }">
      <!-- 左：申请表单 -->
      <div class="apply-main-col">
        <div class="bs-page-card apply-form-card">
          <el-alert
            v-if="!currentForm.flowDefinitionId || !flowEnabled('oa')"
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
            ref="rendererRef"
            v-model="formData"
            :fields="currentForm.fields ?? []"
            :sections="currentForm.sections ?? []"
          />

          <div class="apply-actionbar">
            <div class="actionbar-left">
              <el-button @click="resetForm">{{ t('oa.form.clearDraft') }}</el-button>
              <el-button v-if="prefillOn" plain :loading="prefillLoading" @click="runPrefill">
                {{ t('oa.form.aiPrefill') }}
              </el-button>
            </div>
            <div class="actionbar-right">
              <el-button :loading="draftSaving" @click="saveDraft">{{ t('common.action.saveDraft') }}</el-button>
              <el-button v-if="flowEnabled('oa')" type="primary" :loading="submitting" @click="submit">
                {{ t('common.action.submitApproval') }}
              </el-button>
            </div>
          </div>
        </div>
      </div>

      <!-- 右：辅助栏（审批链 + 最近同类提交 + 相关入口） -->
      <aside v-show="!railCollapsed" class="apply-rail">
        <section class="bs-page-card rail-card">
          <div class="rail-card-header" role="button" tabindex="0" @click="chainOpen = !chainOpen" @keydown.enter="chainOpen = !chainOpen">
            <span class="rail-title">{{ t('oa.form.chainTitle') }}</span>
            <div class="rail-tools" @click.stop>
              <el-button
                v-if="hasFlow"
                link
                size="small"
                :icon="Refresh"
                :loading="previewLoading"
                :title="t('oa.form.chainRefresh')"
                :aria-label="t('oa.form.chainRefresh')"
                @click="loadFlowPreview"
              />
              <el-button link size="small" :icon="chainOpen ? ArrowUp : ArrowDown" @click="chainOpen = !chainOpen" />
            </div>
          </div>
          <div v-show="chainOpen" v-loading="previewLoading" class="rail-body">
            <template v-if="hasFlow">
              <el-empty
                v-if="!previewLoading && !previewNodes.length"
                :description="t('oa.form.flowPreviewEmpty')"
                :image-size="56"
              />
              <template v-else>
                <el-timeline class="chain-timeline">
                  <el-timeline-item
                    v-for="(n, idx) in previewNodes"
                    :key="`${n.seq}-${n.nodeName}`"
                    :type="idx === 0 ? 'primary' : ''"
                    :hollow="idx !== 0"
                  >
                    <div class="chain-node-line">
                      <span class="chain-node-name">{{ n.nodeName }}</span>
                      <el-tag size="small" effect="plain" :type="n.nodeType === 'approval' ? 'primary' : 'info'">
                        {{ nodeTypeTag(n) }}
                      </el-tag>
                    </div>
                    <div v-if="n.approverNames?.length" class="chain-approvers">
                      {{ n.approverNames.join(t('common.format.listSep')) }}
                    </div>
                    <div v-else-if="n.nodeType === 'approval' || n.nodeType === 'executor'" class="chain-approvers is-muted">
                      {{ n.approverNote || t('oa.form.chainPendingNames') }}
                    </div>
                  </el-timeline-item>
                </el-timeline>
                <div class="chain-note">{{ t('oa.form.flowPreviewNote') }}</div>
              </template>
            </template>
            <div v-else class="chain-direct">{{ t('oa.form.directPassTip') }}</div>
          </div>
        </section>

        <section class="bs-page-card rail-card">
          <div class="rail-card-header" role="button" tabindex="0" @click="recentOpen = !recentOpen" @keydown.enter="recentOpen = !recentOpen">
            <div class="rail-title-wrap">
              <span class="rail-title">{{ t('oa.form.recentTitle') }}</span>
              <el-tag v-if="recentItems.length" size="small" type="info" round>{{ recentItems.length }}</el-tag>
            </div>
            <div class="rail-tools" @click.stop>
              <el-button
                link
                size="small"
                :icon="Refresh"
                :loading="recentLoading"
                :aria-label="t('common.action.refresh')"
                @click="loadRecent"
              />
              <el-button link size="small" :icon="recentOpen ? ArrowUp : ArrowDown" @click="recentOpen = !recentOpen" />
            </div>
          </div>
          <div v-show="recentOpen" v-loading="recentLoading" class="rail-body">
            <el-empty
              v-if="!recentLoading && !recentItems.length"
              :description="t('oa.form.recentEmpty')"
              :image-size="56"
            />
            <div v-else class="recent-list">
              <button
                v-for="item in recentItems"
                :key="item.id"
                type="button"
                class="recent-item"
                @click="openRecent(item)"
              >
                <div class="recent-top">
                  <span class="recent-no">{{ item.displayNo }}</span>
                  <StatusTag :status="item.status" i18n-prefix="oa.status" />
                </div>
                <div class="recent-time">{{ item.createTime }}</div>
              </button>
            </div>
          </div>
        </section>

        <section class="bs-page-card rail-card">
          <div class="rail-card-header is-static">
            <span class="rail-title">{{ t('oa.form.relatedTitle') }}</span>
          </div>
          <div class="rail-body related-body">
            <el-button link type="primary" @click="router.push('/oa/my')">{{ t('oa.form.myApplications') }}</el-button>
            <el-button v-permission="'approval:view'" link type="primary" @click="router.push('/approval')">
              {{ t('oa.form.approvalTodo') }}
            </el-button>
          </div>
        </section>
      </aside>
    </div>

    <OaInstanceDetailDrawer v-model:visible="detailVisible" :instance-id="detailId" @changed="loadRecent" />
  </div>
</template>

<style scoped>
.catalog-search {
  margin-bottom: var(--bs-space-3);
}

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

/* ---------- 申请表单页两栏 ---------- */
.oa-apply-page {
  flex-direction: column;
}

.apply-header-card {
  flex-shrink: 0;
}

.apply-meta {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.apply-desc {
  color: var(--bs-color-fg-secondary);
}

.saved-at {
  margin-left: auto;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.apply-columns {
  display: flex;
  flex-direction: row;
  align-items: flex-start;
  gap: var(--bs-space-3);
  width: 100%;
  flex-shrink: 0;
}

.apply-main-col {
  flex: 1 1 0;
  min-width: 0;
}

.apply-form-card {
  display: flex;
  flex-direction: column;
}

.apply-actionbar {
  position: sticky;
  bottom: calc(-1 * var(--bs-layout-content-padding) - 1px);
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
  margin: var(--bs-space-4) calc(-1 * var(--bs-layout-content-padding)) calc(-1 * var(--bs-layout-content-padding));
  padding: var(--bs-space-3) var(--bs-space-4) calc(var(--bs-space-3) + env(safe-area-inset-bottom));
  border-top: 1px solid var(--bs-color-border-subtle);
  background: var(--bs-color-bg-surface);
  border-radius: 0 0 var(--bs-radius-md) var(--bs-radius-md);
  z-index: 2;
}

.actionbar-left,
.actionbar-right {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.apply-rail {
  flex: 0 0 340px;
  width: 340px;
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
  min-width: 0;
}

.rail-card {
  flex-shrink: 0;
}

.rail-card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
  cursor: pointer;
  user-select: none;
}

.rail-card-header.is-static {
  cursor: default;
}

.rail-title-wrap {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.rail-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-sm);
}

.rail-tools {
  display: flex;
  align-items: center;
  gap: var(--bs-space-1);
}

.rail-body {
  margin-top: var(--bs-space-3);
}

.chain-timeline {
  padding-left: var(--bs-space-1);
}

.chain-node-line {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: var(--bs-space-2);
}

.chain-node-name {
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-default);
  font-weight: 500;
}

.chain-approvers {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-secondary);
  line-height: 1.5;
  word-break: break-word;
}

.chain-approvers.is-muted {
  color: var(--bs-color-fg-muted);
}

.chain-note {
  margin-top: var(--bs-space-2);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.chain-direct {
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.6;
}

.recent-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.recent-item {
  display: block;
  width: 100%;
  text-align: left;
  padding: var(--bs-space-2);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-bg-surface);
  cursor: pointer;
  transition: border-color var(--bs-motion-fast) var(--bs-motion-curve);
}

.recent-item:hover {
  border-color: var(--bs-color-primary);
}

.recent-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.recent-no {
  color: var(--bs-color-primary);
  font-size: var(--bs-typography-font-size-sm);
  font-weight: 500;
}

.recent-time {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.related-body {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--bs-space-1);
}

.related-body .el-button + .el-button {
  margin-left: 0;
}

.direct-tip {
  margin-bottom: var(--bs-space-3);
}

@media (max-width: 1100px) {
  .apply-columns {
    flex-direction: column;
  }

  .apply-main-col,
  .apply-rail {
    width: 100%;
    flex: 0 0 auto;
  }
}

@media (max-width: 767px) {
  .apply-actionbar {
    bottom: calc(-1 * var(--bs-layout-content-padding) - 1px);
  }

  .actionbar-right,
  .actionbar-left {
    width: 100%;
  }

  .saved-at {
    margin-left: 0;
    width: 100%;
  }
}
</style>
