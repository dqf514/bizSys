<script setup lang="ts">
/**
 * 模型中心·项目工作台（0.51.0）。
 *
 * 对齐塑车云脑用户熟悉的「项目详情六页签」: 概览 / 报价 / WBS / 工时日报 / 里程碑 / 评审。
 *
 * - **底层全部走统一底座**: 项目与 WBS 是 `prj_*`、报价 / 评审是既有台账、合同信息**只读引用**
 *   `ctr_contract`（模型中心有自己的 UI 与链接，但不双写）；
 * - 工时日报与里程碑真台账属 B 档（`prj_worklog` / `prj_milestone`），本页先给出现有口径的呈现；
 * - 「按标准工序重排甘特图」= 套用工艺模板；已有 WBS 且不勾替换时后端会拒绝（不悄悄抹掉现场进度）。
 */
import { computed, onMounted, reactive, ref, watch } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ProjectGantt from '../components/ProjectGantt.vue'
import {
  acceptTask,
  applyTemplate,
  createProjectTask,
  deleteProjectTask,
  getProject,
  getProjectWorkspace,
  listProjects,
  listProjectTasks,
  listQuotes,
  listReviews,
  listTemplates,
  recordProgress,
  rollbackTask,
  submitTask,
  updateProjectTask,
} from '@/api/project'
import type { ProcessTemplate, Project, ProjectQuote, ProjectReview, ProjectTask, ProjectWorkspace } from '@/api/types'

defineOptions({ name: 'McProjectWorkspace' })

const NS = 'project.center'
const LAST_KEY = 'bs.mcProjectId'

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const loading = ref(false)
const project = ref<Project | null>(null)
const workspace = ref<ProjectWorkspace | null>(null)
const wbs = ref<ProjectTask[]>([])
const quotes = ref<ProjectQuote[]>([])
const reviews = ref<ProjectReview[]>([])
const templates = ref<ProcessTemplate[]>([])
const tab = ref<'overview' | 'quote' | 'wbs' | 'worklog' | 'milestone' | 'review'>('overview')

const projectId = computed(() => Number(route.params.id ?? 0) || 0)

async function resolveProjectId(): Promise<number> {
  if (projectId.value) return projectId.value
  const last = Number(localStorage.getItem(LAST_KEY) ?? 0)
  if (last) return last
  const data = await listProjectsForPick()
  return data
}

async function listProjectsForPick(): Promise<number> {
  const data = await listProjects({ page: 1, size: 1, status: 'executing' })
  const first = data.items?.[0]
  return first ? Number(first.id) : 0
}

async function load() {
  const id = await resolveProjectId()
  if (!id) return
  if (!projectId.value) {
    await router.replace(`/modelcenter/projects/${id}`)
    return
  }
  loading.value = true
  try {
    const [p, ws, tasks, qs, rs, tpls] = await Promise.all([
      getProject(id),
      getProjectWorkspace(id),
      listProjectTasks(id),
      listQuotes({ page: 1, size: 50, filters: { project_id: id } }),
      listReviews({ page: 1, size: 50, filters: { project_id: id } }),
      listTemplates(),
    ])
    project.value = p
    workspace.value = ws
    wbs.value = tasks.items ?? []
    quotes.value = qs.items ?? []
    reviews.value = rs.items ?? []
    templates.value = tpls.items ?? []
    localStorage.setItem(LAST_KEY, String(id))
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})

watch(projectId, () => {
  if (projectId.value) void load()
})

/* ---------------- WBS: 新增 / 进度 / 重排 ---------------- */

const taskDialog = reactive({
  visible: false,
  saving: false,
  id: 0,
  wbsCode: '',
  taskName: '',
  ownerName: '',
  startDate: '',
  endDate: '',
  dependsOn: '',
  progress: 0,
  isCritical: false,
  milestone: false,
  seq: 1,
})

function openTaskDialog(row?: ProjectTask) {
  Object.assign(taskDialog, {
    id: row?.id ?? 0,
    wbsCode: row?.wbsCode ?? '',
    taskName: row?.taskName ?? '',
    ownerName: row?.ownerName ?? '',
    startDate: row?.startDate ?? '',
    endDate: row?.endDate ?? '',
    dependsOn: row?.dependsOn ?? '',
    progress: row?.progress ?? 0,
    isCritical: Boolean(row?.isCritical),
    milestone: Boolean(row?.milestone),
    seq: row?.seq ?? wbs.value.length + 1,
    visible: true,
  })
}

async function saveTask() {
  if (!project.value) return
  if (!taskDialog.taskName.trim()) {
    ElMessage.warning(t(`${NS}.taskNameRequired`))
    return
  }
  taskDialog.saving = true
  try {
    const payload = {
      wbsCode: taskDialog.wbsCode,
      taskName: taskDialog.taskName,
      ownerName: taskDialog.ownerName,
      startDate: taskDialog.startDate || undefined,
      endDate: taskDialog.endDate || undefined,
      dependsOn: taskDialog.dependsOn,
      progress: taskDialog.progress,
      isCritical: taskDialog.isCritical ? 1 : 0,
      milestone: taskDialog.milestone ? 1 : 0,
      seq: taskDialog.seq,
    }
    if (taskDialog.id) {
      await updateProjectTask(taskDialog.id, payload)
    } else {
      await createProjectTask(project.value.id, payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    taskDialog.visible = false
    await load()
  } finally {
    taskDialog.saving = false
  }
}

async function removeTask(row: ProjectTask) {
  await ElMessageBox.confirm(t(`${NS}.deleteTaskConfirm`), t('common.action.delete'), { type: 'warning' })
  await deleteProjectTask(row.id)
  ElMessage.success(t('common.message.deleteSuccess'))
  await load()
}

const progressDialog = reactive({ visible: false, saving: false, id: 0, name: '', progress: 0, note: '' })

function openProgressDialog(row: ProjectTask) {
  Object.assign(progressDialog, {
    id: row.id,
    name: `${row.wbsCode || ''} ${row.taskName}`.trim(),
    progress: row.progress,
    note: '',
    visible: true,
  })
}

async function saveProgress() {
  progressDialog.saving = true
  try {
    await recordProgress(progressDialog.id, { progress: progressDialog.progress, note: progressDialog.note })
    ElMessage.success(t('common.message.saveSuccess'))
    progressDialog.visible = false
    await load()
  } finally {
    progressDialog.saving = false
  }
}

const templateDialog = reactive({ visible: false, saving: false, code: '', replace: false })

function openTemplateDialog() {
  templateDialog.code = templates.value[0]?.code ?? ''
  templateDialog.replace = false
  templateDialog.visible = true
}

async function applyTpl() {
  if (!project.value || !templateDialog.code) return
  templateDialog.saving = true
  try {
    await applyTemplate(project.value.id, { templateCode: templateDialog.code, replace: templateDialog.replace })
    ElMessage.success(t('project.generated', { count: wbs.value.length }))
    templateDialog.visible = false
    await load()
  } finally {
    templateDialog.saving = false
  }
}

const criticalCount = computed(() => wbs.value.filter((r) => r.isCritical).length)

/* ---------------- 工序流转: 接收 / 提交 / 回退 ---------------- */

const submitDialog = reactive({
  visible: false,
  saving: false,
  id: 0,
  name: '',
  manHours: 0,
  cncHours: 0,
  note: '',
  workDate: '',
})
const rollbackDialog = reactive({ visible: false, saving: false, id: 0, name: '', reason: '' })

function statusLabel(status: string) {
  const key = `project.status.${status}`
  const label = t(key)
  return label === key ? status : label
}

/** 今日未更新: 未完工且最近一次进度更新不是今天 */
function notUpdatedToday(row: ProjectTask) {
  if (row.status === 'done') return false
  const at = row.lastProgressAt || ''
  return !at.startsWith(new Date().toISOString().slice(0, 10))
}

async function onAccept(row: ProjectTask) {
  await acceptTask(row.id)
  ElMessage.success(t(`${NS}.accepted`))
  await load()
}

function openSubmit(row: ProjectTask) {
  Object.assign(submitDialog, {
    id: row.id,
    name: `${row.wbsCode || ''} ${row.taskName}`.trim(),
    manHours: 0,
    cncHours: 0,
    note: '',
    workDate: new Date().toISOString().slice(0, 10),
    visible: true,
  })
}

async function saveSubmit() {
  submitDialog.saving = true
  try {
    await submitTask(submitDialog.id, {
      manHours: submitDialog.manHours,
      cncHours: submitDialog.cncHours,
      note: submitDialog.note,
      workDate: submitDialog.workDate || undefined,
    })
    ElMessage.success(t(`${NS}.submitted`))
    submitDialog.visible = false
    await load()
  } finally {
    submitDialog.saving = false
  }
}

function openRollback(row: ProjectTask) {
  Object.assign(rollbackDialog, {
    id: row.id,
    name: `${row.wbsCode || ''} ${row.taskName}`.trim(),
    reason: '',
    visible: true,
  })
}

async function saveRollback() {
  rollbackDialog.saving = true
  try {
    await rollbackTask(rollbackDialog.id, rollbackDialog.reason)
    ElMessage.success(t(`${NS}.rolledBack`))
    rollbackDialog.visible = false
    await load()
  } finally {
    rollbackDialog.saving = false
  }
}

function openInsert(row: ProjectTask) {
  openTaskDialog()
  taskDialog.seq = row.seq + 1
  taskDialog.dependsOn = row.wbsCode || ''
}

/** 行操作按状态给（与塑车云脑一致: 未开始→开工；待接收→接收；进行中→进度/提交/回退） */
function rowActions(row: ProjectTask): string[] {
  const acts: string[] = []
  if (row.status === 'pending') acts.push('accept')
  if (row.status === 'to_accept') acts.push('accept', 'progress')
  if (row.status === 'doing') acts.push('progress', 'submit', 'rollback')
  if (row.status === 'done' || row.status === 'delayed') acts.push('rollback')
  acts.push('insert', 'edit', 'delete')
  return acts
}

async function onRowAction(key: string, row: ProjectTask) {
  if (key === 'accept') return onAccept(row)
  if (key === 'progress') return openProgressDialog(row)
  if (key === 'submit') return openSubmit(row)
  if (key === 'rollback') return openRollback(row)
  if (key === 'insert') return openInsert(row)
  if (key === 'edit') return openTaskDialog(row)
  if (key === 'delete') return removeTask(row)
  return undefined
}
</script>

<template>
  <div class="bs-page bs-page--scroll" v-loading="loading">
    <div v-if="project" class="ws-head bs-page-card">
      <div class="ws-title">
        <span class="ws-no">{{ project.projectNo }}</span>
        <span class="ws-name">{{ project.name }}</span>
      </div>
      <div class="ws-meta">
        <span>{{ t('project.customerName') }}: {{ project.customerName || '-' }}</span>
        <span>{{ t('project.center.type') }}: {{ project.projectType ? t(`project.projectType.${project.projectType}`) : '-' }}</span>
        <span>{{ t('project.center.secrecy') }}: {{ project.secrecyLevel ? t(`project.secrecy.${project.secrecyLevel}`) : '-' }}</span>
        <span>{{ t('project.center.revision') }}: {{ project.currentRevision || '-' }}</span>
      </div>

      <el-descriptions :column="4" border size="small" class="ws-desc">
        <el-descriptions-item :label="t('project.contractNo')">
          <template v-if="workspace?.contract">
            <el-button link type="primary" @click="router.push(workspace.contract.link)">
              {{ workspace.contract.contractNo || workspace.contract.name }}
            </el-button>
          </template>
          <span v-else>-</span>
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.center.contractAmount')">
          {{ workspace?.contract?.amount ?? '-' }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.center.budgetManHour')">{{ project.budgetManHour }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.center.budgetCncHour')">{{ project.budgetCncHour }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.startDate')">{{ project.startDate || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.endDate')">{{ project.endDate || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="t('project.center.milestone')">
          {{ workspace?.summary.milestoneCount ?? 0 }} / {{ t('project.center.delayed') }} {{ workspace?.summary.milestoneDelayed ?? 0 }}
        </el-descriptions-item>
        <el-descriptions-item :label="t('project.progress')">{{ project.progress }}%</el-descriptions-item>
      </el-descriptions>
    </div>

    <div class="bs-page-card ws-tabs">
      <el-tabs v-model="tab">
        <!-- 概览 -->
        <el-tab-pane :label="t(`${NS}.tab.overview`)" name="overview">
          <div v-if="workspace" class="ws-overview">
            <h4 class="ws-sec">{{ t('project.description') }}</h4>
            <p class="ws-text">{{ project?.description || t(`${NS}.noRemark`) }}</p>

            <h4 class="ws-sec">{{ t(`${NS}.progressToday`) }}</h4>
            <div class="ws-kv">
              <span>{{ t(`${NS}.openWbs`) }}: {{ workspace.progress.total }}</span>
              <span>{{ t(`${NS}.updatedToday`) }}: {{ workspace.progress.updatedToday }}</span>
              <span>{{ t(`${NS}.notUpdatedToday`) }}: {{ workspace.progress.notUpdatedToday }}</span>
              <span>{{ t(`${NS}.lastUpdated`) }}: {{ workspace.progress.lastUpdatedAt || '-' }}</span>
            </div>

            <h4 class="ws-sec">{{ t(`${NS}.closedLoop`) }}</h4>
            <div class="ws-kv">
              <span>{{ t('project.center.status') }}: {{ t(`project.status.${workspace.summary.status}`) }}</span>
              <span>{{ t(`${NS}.quoteCount`) }}: {{ workspace.summary.quoteCount }}</span>
              <span>{{ t(`${NS}.wbsCount`) }}: {{ workspace.summary.wbsCount }}</span>
              <span>{{ t(`${NS}.milestoneCount`) }}: {{ workspace.summary.milestoneCount }}</span>
              <span>{{ t(`${NS}.reviewRounds`) }}: {{ workspace.summary.reviewRounds }}</span>
              <span>{{ t(`${NS}.openReviewItems`) }}: {{ workspace.summary.openReviewItems }}</span>
            </div>

            <h4 class="ws-sec">{{ t(`${NS}.currentWbs`) }}</h4>
            <div v-if="workspace.currentWbs" class="ws-current">
              <el-tag size="small">{{ workspace.currentWbs.wbsCode || '-' }}</el-tag>
              <span>{{ workspace.currentWbs.name }}</span>
              <span class="ws-muted">{{ workspace.currentWbs.ownerName || t(`${NS}.unassigned`) }}</span>
              <span class="ws-muted">{{ workspace.currentWbs.startDate }} ~ {{ workspace.currentWbs.endDate }}</span>
            </div>
            <el-empty v-else :description="t(`${NS}.noCurrentWbs`)" :image-size="60" />
          </div>
        </el-tab-pane>

        <!-- 报价 -->
        <el-tab-pane :label="t(`${NS}.tab.quote`)" name="quote">
          <div class="ws-toolbar">
            <el-button type="primary" @click="router.push('/project/quotes')">{{ t(`${NS}.gotoQuotes`) }}</el-button>
          </div>
          <el-table :data="quotes" size="small" border>
            <el-table-column prop="versionNo" :label="t('project.quote.versionNo')" width="120" />
            <el-table-column prop="totalAmount" :label="t('project.quote.totalAmount')" width="140" />
            <el-table-column prop="status" :label="t('common.form.status')" width="110" />
            <el-table-column prop="createByName" :label="t('project.quote.createByName')" min-width="120" />
            <el-table-column prop="createTime" :label="t('common.form.createTime')" width="160" />
          </el-table>
        </el-tab-pane>

        <!-- WBS -->
        <el-tab-pane :label="t(`${NS}.tab.wbs`)" name="wbs">
          <div class="ws-toolbar">
            <el-button type="primary" @click="openTaskDialog()">{{ t(`${NS}.addTask`) }}</el-button>
            <el-button @click="openTemplateDialog()">{{ t(`${NS}.rebuildGantt`) }}</el-button>
            <span class="ws-muted">
              {{ t(`${NS}.taskSummary`, { total: wbs.length, critical: criticalCount }) }}
            </span>
          </div>

          <div class="ws-gantt">
            <ProjectGantt :items="wbs" :loading="loading" />
          </div>

          <el-table :data="wbs" size="small" border class="ws-wbs-table">
            <el-table-column prop="wbsCode" :label="t(`${NS}.col.code`)" width="90" />
            <el-table-column prop="taskName" :label="t(`${NS}.col.name`)" min-width="180" show-overflow-tooltip />
            <el-table-column prop="ownerName" :label="t(`${NS}.col.owner`)" width="110" />
            <el-table-column prop="startDate" :label="t(`${NS}.col.start`)" width="115" />
            <el-table-column prop="endDate" :label="t(`${NS}.col.end`)" width="115" />
            <el-table-column prop="dependsOn" :label="t(`${NS}.col.depends`)" width="110" />
            <el-table-column prop="progress" :label="t(`${NS}.col.progress`)" width="80" />
            <el-table-column :label="t(`${NS}.col.critical`)" width="90">
              <template #default="{ row }">
                <el-tag v-if="row.isCritical" size="small" type="warning">{{ t(`${NS}.critical`) }}</el-tag>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column :label="t(`${NS}.col.actualHours`)" width="150">
              <template #default="{ row }">{{ row.actualManHours }} / {{ row.actualCncHours }}</template>
            </el-table-column>
            <el-table-column :label="t('common.form.status')" width="130">
              <template #default="{ row }">
                <el-tag size="small" :type="row.status === 'done' ? 'success' : row.status === 'doing' ? 'warning' : 'info'">
                  {{ statusLabel(row.status) }}
                </el-tag>
                <el-tag v-if="notUpdatedToday(row)" size="small" type="danger" class="ws-tag">
                  {{ t(`${NS}.notUpdatedToday`) }}
                </el-tag>
              </template>
            </el-table-column>
            <el-table-column :label="t(`${NS}.col.lastUpdate`)" width="170">
              <template #default="{ row }">
                <span v-if="row.lastProgressAt">{{ row.lastProgressAt }} · {{ row.lastProgressBy }}</span>
                <span v-else>-</span>
              </template>
            </el-table-column>
            <el-table-column :label="t('common.action.operate')" width="260" fixed="right">
              <template #default="{ row }">
                <el-button
                  v-for="key in rowActions(row)"
                  :key="key"
                  link
                  :type="key === 'delete' ? 'danger' : 'primary'"
                  @click="onRowAction(key, row)"
                >
                  {{ t(`${NS}.action.${key}`) }}
                </el-button>
              </template>
            </el-table-column>
          </el-table>
        </el-tab-pane>

        <!-- 工时日报 -->
        <el-tab-pane :label="t(`${NS}.tab.worklog`)" name="worklog">
          <el-alert :title="t(`${NS}.worklogPending`)" type="info" :closable="false" />
        </el-tab-pane>

        <!-- 里程碑 -->
        <el-tab-pane :label="t(`${NS}.tab.milestone`)" name="milestone">
          <el-alert :title="t(`${NS}.milestoneHint`)" type="info" :closable="false" class="ws-alert" />
          <el-table :data="workspace?.milestones ?? []" size="small" border>
            <el-table-column prop="wbsCode" :label="t(`${NS}.col.code`)" width="90" />
            <el-table-column prop="name" :label="t(`${NS}.col.name`)" min-width="180" />
            <el-table-column prop="endDate" :label="t(`${NS}.col.end`)" width="115" />
            <el-table-column prop="status" :label="t('common.form.status')" width="100" />
          </el-table>
        </el-tab-pane>

        <!-- 评审 -->
        <el-tab-pane :label="t(`${NS}.tab.review`)" name="review">
          <div class="ws-toolbar">
            <el-button type="primary" @click="router.push('/project/reviews')">{{ t(`${NS}.gotoReviews`) }}</el-button>
          </div>
          <el-table :data="reviews" size="small" border>
            <el-table-column prop="roundNo" :label="t('project.review.roundNo')" width="90" />
            <el-table-column prop="title" :label="t('project.review.name')" min-width="180" show-overflow-tooltip />
            <el-table-column prop="revision" :label="t('project.review.revision')" width="100" />
            <el-table-column prop="status" :label="t('common.form.status')" width="110" />
            <el-table-column prop="reviewDate" :label="t('project.review.reviewDate')" width="120" />
          </el-table>
        </el-tab-pane>
      </el-tabs>
    </div>

    <!-- 新增 / 编辑工序 -->
    <el-dialog v-model="taskDialog.visible" :title="t(`${NS}.taskDialog`)" width="var(--bs-layout-dialog-md)" append-to-body>
      <el-form label-position="top">
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.code`)">
              <el-input v-model="taskDialog.wbsCode" maxlength="32" />
            </el-form-item>
          </el-col>
          <el-col :span="16">
            <el-form-item :label="t(`${NS}.col.name`)" required>
              <el-input v-model="taskDialog.taskName" maxlength="255" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.owner`)"><el-input v-model="taskDialog.ownerName" maxlength="64" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.start`)">
              <el-date-picker v-model="taskDialog.startDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.end`)">
              <el-date-picker v-model="taskDialog.endDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.depends`)"><el-input v-model="taskDialog.dependsOn" maxlength="255" /></el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.progress`)">
              <el-input-number v-model="taskDialog.progress" :min="0" :max="100" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="t(`${NS}.col.seq`)">
              <el-input-number v-model="taskDialog.seq" :min="1" style="width: 100%" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-checkbox v-model="taskDialog.isCritical">{{ t(`${NS}.col.critical`) }}</el-checkbox>
        <el-checkbox v-model="taskDialog.milestone" class="ws-check">{{ t('project.milestone') }}</el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="taskDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="taskDialog.saving" @click="saveTask">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 更新今日进度 -->
    <el-dialog v-model="progressDialog.visible" :title="t(`${NS}.updateProgress`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.col.name`)">
          <span>{{ progressDialog.name }}</span>
        </el-form-item>
        <el-form-item :label="t(`${NS}.col.progress`)">
          <el-input-number v-model="progressDialog.progress" :min="0" :max="100" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t('project.progressLog.note')">
          <el-input v-model="progressDialog.note" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="progressDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="progressDialog.saving" @click="saveProgress">{{ t('common.action.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 提交完工 -->
    <el-dialog v-model="submitDialog.visible" :title="t(`${NS}.action.submit`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.col.name`)"><span>{{ submitDialog.name }}</span></el-form-item>
        <el-form-item :label="t(`${NS}.col.manHours`)" required>
          <el-input-number v-model="submitDialog.manHours" :min="0" :precision="1" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.col.cncHours`)" required>
          <el-input-number v-model="submitDialog.cncHours" :min="0" :precision="1" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t(`${NS}.col.workDate`)">
          <el-date-picker v-model="submitDialog.workDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
        </el-form-item>
        <el-form-item :label="t('project.progressLog.note')">
          <el-input v-model="submitDialog.note" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="submitDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="submitDialog.saving" @click="saveSubmit">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>

    <!-- 回退 -->
    <el-dialog v-model="rollbackDialog.visible" :title="t(`${NS}.action.rollback`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t(`${NS}.col.name`)"><span>{{ rollbackDialog.name }}</span></el-form-item>
        <el-form-item :label="t(`${NS}.rollbackReason`)" required>
          <el-input v-model="rollbackDialog.reason" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="rollbackDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="rollbackDialog.saving" @click="saveRollback">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>

    <!-- 按标准工序重排 -->
    <el-dialog v-model="templateDialog.visible" :title="t(`${NS}.rebuildGantt`)" width="var(--bs-layout-dialog-sm)" append-to-body>
      <el-form label-position="top">
        <el-form-item :label="t('project.wbs.template')">
          <el-select v-model="templateDialog.code" style="width: 100%">
            <el-option v-for="tpl in templates" :key="tpl.code" :label="`${tpl.name} (${tpl.itemCount})`" :value="tpl.code" />
          </el-select>
        </el-form-item>
        <el-checkbox v-model="templateDialog.replace">{{ t(`${NS}.replaceWbs`) }}</el-checkbox>
      </el-form>
      <template #footer>
        <el-button @click="templateDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="templateDialog.saving" @click="applyTpl">{{ t('common.action.confirm') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.ws-head {
  padding: var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
}

.ws-title {
  display: flex;
  align-items: baseline;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-1);
}

.ws-no {
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  color: var(--bs-color-fg-secondary);
}

.ws-name {
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 700;
}

.ws-meta {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}

.ws-tabs {
  padding: var(--bs-space-3) var(--bs-space-4);
}

.ws-toolbar {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  margin-bottom: var(--bs-space-3);
}

.ws-gantt {
  margin-bottom: var(--bs-space-3);
}

.ws-sec {
  margin: var(--bs-space-4) 0 var(--bs-space-2);
  font-weight: 600;
}

.ws-text {
  margin: 0;
  color: var(--bs-color-fg-secondary);
}

.ws-kv {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-4);
}

.ws-current {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
}

.ws-muted {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-sm);
}

.ws-alert {
  margin-bottom: var(--bs-space-3);
}

.ws-check {
  margin-left: var(--bs-space-3);
}

.ws-tag {
  margin-left: 4px;
}
</style>
