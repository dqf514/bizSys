<script setup lang="ts">
/**
 * 项目评审列表（模型中心 0.35.0）。
 *
 * 评审轮次只有 open / closed 两态：关闭走统一状态机的 `close` 边（带「无未关闭意见」守卫），
 * 在详情页的 `TransitionBar` 里点；列表页只负责检索与维护。
 *
 * 评审**不是审批单据**（不进审批引擎），所以新建 / 编辑只有「保存」一个按钮。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ListPage from '@/components/list/ListPage.vue'
import SearchBar, { type SearchField } from '@/components/list/SearchBar.vue'
import StatusTabs, { type StatusTabItem } from '@/components/list/StatusTabs.vue'
import ListTable, { type ListColumn } from '@/components/list/ListTable.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import UserSelect from '@/components/form/UserSelect.vue'
import ProjectSelect from '../components/ProjectSelect.vue'
import { useListPage } from '@/composables/useListPage'
import { useRowBusy } from '@/composables/useRowBusy'
import { useDictOptions } from '@/composables/useDict'
import {
  createReview,
  deleteReview,
  deleteReviewAttachment,
  downloadReviewAttachment,
  listReviews,
  reviewCounts,
  updateReview,
  uploadReviewAttachment,
} from '@/api/project'
import { getUploadPolicy } from '@/api/uploadSettings'
import type { ProjectReview, ReviewConclusion } from '@/api/types'

defineOptions({ name: 'ReviewList' })

const { t } = useI18n()
const router = useRouter()
const busy = useRowBusy()
const conclusionDict = useDictOptions('mc_review_conclusion')

/** `SearchBar` 的 v-model 是 `Record<string, unknown>`，读出时显式转字符串 */
const searchModel = ref<Record<string, unknown>>({ q: '', conclusion: '' })
const keyword = () => String(searchModel.value.q ?? '') || undefined
const conclusionFilter = () => String(searchModel.value.conclusion ?? '') || undefined

const searchFields = computed<SearchField[]>(() => [
  {
    key: 'q',
    labelKey: 'project.review.searchLabel',
    placeholderKey: 'project.review.searchPlaceholder',
    width: 240,
  },
  {
    key: 'conclusion',
    labelKey: 'project.review.conclusion',
    type: 'select',
    options: conclusionDict.opts.value,
    width: 150,
  },
])

const statusTabs = ref<StatusTabItem[]>([
  { value: 'all', labelKey: 'common.action.all', count: 0 },
  { value: 'open', labelKey: 'project.review.status.open', count: 0 },
  { value: 'closed', labelKey: 'project.review.status.closed', count: 0 },
])

const list = useListPage<ProjectReview>({
  fetch: async (params) => {
    const data = await listReviews({ ...params, q: keyword(), filters: { conclusion: conclusionFilter() } })
    return { items: data.items ?? [], total: data.total ?? 0 }
  },
  defaultStatus: 'all',
  onLoaded: () => {
    void loadCounts()
  },
})

async function loadCounts() {
  await list.loadCounts(reviewCounts, statusTabs.value)
}

onMounted(() => void loadCounts())

/** 「重置」要连搜索框一起清 —— `useListPage.reset()` 只清它自己的 query，关键词在本页的 searchModel 里 */
function onReset() {
  searchModel.value = { q: '', conclusion: '' }
  list.reset()
}

const columns: ListColumn[] = [
  { prop: 'projectNo', labelKey: 'project.projectNo', width: 150 },
  { prop: 'roundNo', labelKey: 'project.review.roundNo', width: 80, align: 'right', sortable: 'round_no' },
  { prop: 'revision', labelKey: 'project.review.revision', width: 100 },
  { prop: 'title', labelKey: 'project.review.name', minWidth: 180 },
  { prop: 'wbsCode', labelKey: 'project.review.wbsCode', width: 110 },
  { prop: 'reviewDate', labelKey: 'project.review.reviewDate', width: 120, sortable: 'review_date' },
  { prop: 'conclusion', labelKey: 'project.review.conclusion', width: 110 },
  { prop: 'itemCount', labelKey: 'project.review.itemCount', width: 90, align: 'right' },
  { prop: 'openItemCount', labelKey: 'project.review.openItemCount', width: 110, align: 'right' },
  { prop: 'statusText', labelKey: 'common.form.status', width: 100, sortable: 'status' },
  { prop: 'createTime', labelKey: 'common.form.createTime', width: 160, sortable: 'create_time' },
]

/** 结论文案优先走字典（支持英文标签），字典没加载时回落 i18n 键 */
const CONCLUSION_KEYS: Record<string, string> = {
  pending: 'project.review.conclusionLabel.pending',
  pass: 'project.review.conclusionLabel.pass',
  conditional: 'project.review.conclusionLabel.conditional',
  fail: 'project.review.conclusionLabel.fail',
}

function conclusionLabel(value: string): string {
  const hit = conclusionDict.opts.value.find((o) => o.value === value)
  if (hit) return hit.label
  const key = CONCLUSION_KEYS[value]
  return key ? t(key) : value || '-'
}

function conclusionTag(value: string): 'success' | 'warning' | 'info' | 'danger' | 'primary' {
  if (value === 'pass') return 'success'
  if (value === 'conditional') return 'warning'
  if (value === 'fail') return 'danger'
  return 'info'
}

function statusTag(status: string): 'success' | 'info' {
  return status === 'closed' ? 'success' : 'info'
}

/* ---------------- 新建 / 编辑 ---------------- */

const dialog = reactive({ visible: false, loading: false, id: 0 })
const form = reactive({
  projectId: null as number | null,
  roundNo: 1,
  revision: '',
  title: '',
  wbsCode: '',
  reviewDate: '',
  participants: '',
  internalIds: [] as number[],
  customerTags: [] as string[],
  attachments: [] as { id: number; name: string }[],
  conclusion: 'pending' as ReviewConclusion,
  remark: '',
  version: undefined as number | undefined,
})

const fileInputRef = ref<HTMLInputElement | null>(null)
const uploadAccept = ref('')
const uploading = ref(false)

onMounted(async () => {
  try {
    const p = await getUploadPolicy('project_review')
    uploadAccept.value = p.accept
  } catch {
    uploadAccept.value = ''
  }
})

function openFilePicker() {
  fileInputRef.value?.click()
}

async function onFilesChosen(ev: Event) {
  const input = ev.target as HTMLInputElement
  const files = Array.from(input.files || [])
  if (!files.length) return
  uploading.value = true
  try {
    for (const f of files) {
      const saved = await uploadReviewAttachment(f)
      form.attachments.push({ id: saved.id, name: saved.name })
    }
  } catch {
    /* http notified */
  } finally {
    uploading.value = false
    input.value = ''
  }
}

async function removeAttachment(aid: number) {
  try {
    await ElMessageBox.confirm(
      t('project.review.removeAttachmentConfirm'),
      t('common.action.delete'),
      { type: 'warning' },
    )
  } catch {
    return
  }
  try {
    await deleteReviewAttachment(aid)
    form.attachments = form.attachments.filter((a) => a.id !== aid)
  } catch {
    /* http notified */
  }
}

function downloadAttachment(item: { id: number; name: string }) {
  void downloadReviewAttachment(item.id, item.name)
}

function openCreate() {
  dialog.id = 0
  form.projectId = null
  form.roundNo = 1
  form.revision = ''
  form.title = ''
  form.wbsCode = ''
  form.reviewDate = ''
  form.participants = ''
  form.internalIds = []
  form.customerTags = []
  form.attachments = []
  form.conclusion = 'pending'
  form.remark = ''
  form.version = undefined
  dialog.visible = true
}

function openEdit(row: ProjectReview) {
  dialog.id = row.id
  form.projectId = row.projectId
  form.roundNo = row.roundNo
  form.revision = row.revision
  form.title = row.title
  form.wbsCode = row.wbsCode
  form.reviewDate = row.reviewDate
  form.participants = row.participants
  form.internalIds = [...(row.internalParticipantIds || [])]
  form.customerTags = row.customerParticipants ? row.customerParticipants.split(',').filter(Boolean) : []
  form.attachments = (row.attachments || []).map((a) => ({ id: a.id, name: a.name }))
  form.conclusion = row.conclusion
  form.remark = row.remark
  form.version = row.version
  dialog.visible = true
}

async function save() {
  if (!form.projectId) {
    ElMessage.warning(t('project.review.projectRequired'))
    return
  }
  dialog.loading = true
  const payload = {
    projectId: form.projectId,
    roundNo: form.roundNo,
    revision: form.revision,
    title: form.title,
    wbsCode: form.wbsCode,
    reviewDate: form.reviewDate || undefined,
    participants: form.participants,
    customerParticipants: form.customerTags.join(','),
    internalParticipantIds: form.internalIds,
    attachmentIds: form.attachments.map((a) => a.id),
    conclusion: form.conclusion,
    remark: form.remark,
    version: form.version,
  }
  try {
    if (dialog.id) {
      await updateReview(dialog.id, payload)
    } else {
      await createReview(payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    list.refresh()
  } catch {
    /* http notifies */
  } finally {
    dialog.loading = false
  }
}

function openDetail(row: ProjectReview) {
  void router.push(`/project/reviews/${row.id}`)
}

function reviewActions(row: ProjectReview): ActionItem[] {
  const actions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
  // 已关闭的轮次是证据：服务端拒绝改删（99113），这里直接不渲染按钮
  if (row.status === 'open') {
    actions.push({ key: 'edit', tip: 'common.action.edit', perm: 'project:review:edit' })
  }
  return actions
}

async function onAction(key: string, row: ProjectReview) {
  if (key === 'detail') {
    openDetail(row)
    return
  }
  if (key === 'edit') {
    openEdit(row)
    return
  }
  if (key === 'delete') {
    try {
      await busy.run(row.id, async () => {
        await deleteReview(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
        list.refresh()
      })
    } catch {
      /* http notifies */
    }
  }
}
</script>

<template>
  <ListPage :title="t('project.review.title')" :loading="list.loading.value">
    <template #actions>
      <el-button v-permission="'project:review:create'" type="primary" size="small" @click="openCreate">
        {{ t('project.review.create') }}
      </el-button>
    </template>

    <template #searchBar>
      <SearchBar v-model="searchModel" :fields="searchFields" @search="list.search" @reset="onReset" />
    </template>

    <template #statusTabs>
      <StatusTabs
        :tabs="statusTabs"
        :model-value="String(list.query.status)"
        @update:model-value="list.setStatus"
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
        <template #projectNo="{ row }">
          <el-button link type="primary" @click="openDetail(row)">
            {{ row.projectNo || '-' }}
          </el-button>
        </template>
        <template #conclusion="{ row }">
          <el-tag size="small" effect="light" round :type="conclusionTag(String(row.conclusion))">
            {{ conclusionLabel(String(row.conclusion)) }}
          </el-tag>
        </template>
        <template #statusText="{ row }">
          <el-tag size="small" effect="light" round :type="statusTag(String(row.status))">
            {{ row.statusText || row.status }}
          </el-tag>
        </template>
        <template #extraColumns>
          <el-table-column
            :label="t('common.action.operate')"
            width="90"
            fixed="right"
            align="center"
            header-align="center"
          >
            <template #default="{ row }">
              <ActionBar :actions="reviewActions(row)" @select="(k) => onAction(k, row)" />
            </template>
          </el-table-column>
        </template>
      </ListTable>
    </template>
  </ListPage>

  <el-dialog
    v-model="dialog.visible"
    :title="dialog.id ? t('project.review.edit') : t('project.review.create')"
    width="var(--bs-layout-dialog-md)"
    append-to-body
  >
    <el-form :model="form" label-width="110px">
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="t('project.review.projectId')">
            <ProjectSelect v-model="form.projectId" :placeholder="t('project.review.selectProject')" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.review.roundNo')">
            <el-input-number v-model="form.roundNo" :min="1" :precision="0" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.review.revision')">
            <el-input v-model="form.revision" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.review.wbsCode')">
            <el-input v-model="form.wbsCode" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.review.name')">
            <el-input v-model="form.title" maxlength="255" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.review.reviewDate')">
            <el-date-picker v-model="form.reviewDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="t('project.review.conclusion')">
            <el-select v-model="form.conclusion" style="width: 100%">
              <el-option
                v-for="opt in conclusionDict.opts.value"
                :key="opt.value"
                :label="opt.label"
                :value="opt.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.review.internalParticipants')">
            <UserSelect v-model="form.internalIds" multiple />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.review.customerParticipants')">
            <el-select
              v-model="form.customerTags"
              multiple
              filterable
              allow-create
              default-first-option
              :placeholder="t('project.review.customerParticipantsPlaceholder')"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('project.review.attachmentsLabel')">
            <div class="review-att-box">
              <div class="att-toolbar">
                <el-button size="small" :loading="uploading" @click="openFilePicker">
                  {{ t('project.review.uploadAttachment') }}
                </el-button>
                <span class="att-hint">{{ t('project.review.attachmentsHint') }}</span>
              </div>
              <input ref="fileInputRef" type="file" multiple :accept="uploadAccept" class="hidden-file" @change="onFilesChosen" />
              <div v-for="item in form.attachments" :key="item.id" class="att-row">
                <el-button link type="primary" @click="downloadAttachment(item)">{{ item.name }}</el-button>
                <el-button link type="danger" size="small" @click="removeAttachment(item.id)">
                  {{ t('common.action.delete') }}
                </el-button>
              </div>
            </div>
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="t('common.form.remark')">
            <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="dialog.visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="dialog.loading" @click="save">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
.review-att-box {
  width: 100%;
}

.att-toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  flex-wrap: wrap;
}

.att-hint {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.hidden-file {
  display: none;
}

.att-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  border-bottom: 1px solid var(--bs-color-border-subtle);
}
</style>
