<script setup lang="ts">
/**
 * 模型中心·运营看板（0.51.0）。
 *
 * **工序视角**（对齐塑车云脑的运营看板）：在管项目 / 待接收工序 / 逾期未完成工序 / 负责人负荷。
 * 口径全部由后端 `GET /project/center/board` 现算（逾期、当前工序、预警都不落库）。
 */
import { onMounted, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { getOpsBoard } from '@/api/project'
import type { OpsBoard } from '@/api/types'

defineOptions({ name: 'McOpsBoard' })

const NS = 'project.center'
const { t } = useI18n()
const router = useRouter()

const loading = ref(false)
const board = ref<OpsBoard | null>(null)

async function load() {
  loading.value = true
  try {
    board.value = await getOpsBoard()
  } finally {
    loading.value = false
  }
}

onMounted(() => {
  void load()
})

function openProject(id: number) {
  void router.push(`/modelcenter/projects/${id}`)
}

function statusText(status: string) {
  return t(`project.status.${status}`)
}
</script>

<template>
  <div class="bs-page bs-page--scroll" v-loading="loading">
    <div class="board-head">
      <h2 class="board-title">{{ t(`${NS}.boardTitle`) }}</h2>
      <el-button @click="load">{{ t('common.action.refresh') }}</el-button>
    </div>

    <div v-if="board" class="board-kpis">
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.total`) }}</div>
        <div class="kpi-value">{{ board.kpi.total }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.running`) }}</div>
        <div class="kpi-value">{{ board.kpi.running }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.overdue`) }}</div>
        <div class="kpi-value danger">{{ board.kpi.overdue }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.milestoneDelayed`) }}</div>
        <div class="kpi-value danger">{{ board.kpi.milestoneDelayed }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.openReviewItems`) }}</div>
        <div class="kpi-value">{{ board.kpi.openReviewItems }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.pendingQuotes`) }}</div>
        <div class="kpi-value">{{ board.kpi.pendingQuotes }}</div>
      </div>
      <div class="kpi-card">
        <div class="kpi-label">{{ t(`${NS}.kpi.myTodos`) }}</div>
        <div class="kpi-value">{{ board.kpi.myTodos }}</div>
      </div>
    </div>

    <section v-if="board" class="bs-page-card board-sec">
      <h4 class="board-sec-title">{{ t(`${NS}.projects`) }} ({{ board.projects.length }})</h4>
      <el-table :data="board.projects" size="small" border>
        <el-table-column prop="projectNo" :label="t('project.projectNo')" min-width="130" show-overflow-tooltip />
        <el-table-column prop="name" :label="t('project.name')" min-width="180" show-overflow-tooltip />
        <el-table-column prop="customerName" :label="t('project.customerName')" min-width="130" show-overflow-tooltip />
        <el-table-column :label="t('common.form.status')" width="100">
          <template #default="{ row }">
            <el-tag size="small" :type="row.status === 'closed' ? 'success' : 'info'">{{ statusText(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column prop="managerName" :label="t('project.managerName')" width="110" />
        <el-table-column :label="t(`${NS}.currentWbs`)" min-width="200" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.currentWbs">{{ row.currentWbs.wbsCode }} {{ row.currentWbs.name }}</span>
            <span v-else>-</span>
          </template>
        </el-table-column>
        <el-table-column :label="t(`${NS}.col.owner`)" width="110">
          <template #default="{ row }">{{ row.currentWbs?.ownerName || '-' }}</template>
        </el-table-column>
        <el-table-column prop="progress" :label="t('project.progress')" width="90" />
        <el-table-column prop="endDate" :label="t('project.endDate')" width="115" />
        <el-table-column :label="t(`${NS}.alerts`)" min-width="200">
          <template #default="{ row }">
            <el-tag v-if="row.alerts.overdueWbs" size="small" type="danger" class="alert-tag">
              {{ t(`${NS}.overdueWbs`) }} {{ row.alerts.overdueWbs }}
            </el-tag>
            <el-tag v-if="row.alerts.criticalWbs" size="small" type="warning" class="alert-tag">
              {{ t(`${NS}.criticalWbs`) }} {{ row.alerts.criticalWbs }}
            </el-tag>
            <el-tag v-if="row.alerts.pendingAccept" size="small" type="info" class="alert-tag">
              {{ t(`${NS}.pendingAccept`) }} {{ row.alerts.pendingAccept }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="t('common.action.operate')" width="90" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openProject(row.id)">{{ t('common.action.view') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <section v-if="board" class="bs-page-card board-sec">
      <h4 class="board-sec-title">{{ t(`${NS}.pendingAccept`) }} ({{ board.pendingAccept.length }})</h4>
      <el-table :data="board.pendingAccept" size="small" border>
        <el-table-column prop="projectNo" :label="t('project.projectNo')" min-width="130" />
        <el-table-column prop="wbsCode" :label="t(`${NS}.col.code`)" width="90" />
        <el-table-column prop="name" :label="t(`${NS}.col.name`)" min-width="180" show-overflow-tooltip />
        <el-table-column prop="ownerName" :label="t(`${NS}.col.owner`)" width="110" />
        <el-table-column prop="startDate" :label="t(`${NS}.col.start`)" width="115" />
        <el-table-column :label="t('common.action.operate')" width="110" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" @click="openProject(row.projectId)">{{ t(`${NS}.gotoWorkspace`) }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <section v-if="board" class="bs-page-card board-sec">
      <h4 class="board-sec-title">{{ t(`${NS}.overdueWbs`) }} ({{ board.overdueWbs.length }})</h4>
      <el-table :data="board.overdueWbs" size="small" border>
        <el-table-column prop="projectNo" :label="t('project.projectNo')" min-width="130" />
        <el-table-column prop="wbsCode" :label="t(`${NS}.col.code`)" width="90" />
        <el-table-column prop="name" :label="t(`${NS}.col.name`)" min-width="180" show-overflow-tooltip />
        <el-table-column prop="ownerName" :label="t(`${NS}.col.owner`)" width="110" />
        <el-table-column prop="endDate" :label="t(`${NS}.col.end`)" width="115" />
        <el-table-column :label="t(`${NS}.overdueDays`)" width="100">
          <template #default="{ row }">
            <el-tag size="small" type="danger">{{ row.overdueDays }}</el-tag>
          </template>
        </el-table-column>
      </el-table>
    </section>

    <section v-if="board" class="bs-page-card board-sec">
      <h4 class="board-sec-title">{{ t(`${NS}.owners`) }}</h4>
      <el-table :data="board.owners" size="small" border>
        <el-table-column prop="ownerName" :label="t(`${NS}.col.owner`)" min-width="120" />
        <el-table-column prop="projects" :label="t(`${NS}.ownerProjects`)" width="110" />
        <el-table-column prop="openWbs" :label="t(`${NS}.ownerOpenWbs`)" width="120" />
        <el-table-column prop="pendingAccept" :label="t(`${NS}.pendingAccept`)" width="110" />
        <el-table-column prop="overdueWbs" :label="t(`${NS}.overdueWbs`)" width="110" />
        <el-table-column prop="hours" :label="t(`${NS}.ownerHours`)" width="130" />
      </el-table>
    </section>
  </div>
</template>

<style scoped>
.board-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: var(--bs-space-3);
}

.board-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
}

.board-kpis {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(150px, 1fr));
  gap: var(--bs-space-3);
  margin-bottom: var(--bs-space-4);
}

.kpi-card {
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-bg-surface);
}

.kpi-label {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.kpi-value {
  margin-top: 4px;
  font-size: var(--bs-typography-font-size-xl);
  font-weight: 700;
}

.kpi-value.danger {
  color: var(--bs-color-semantic-danger);
}

.board-sec {
  padding: var(--bs-space-3) var(--bs-space-4);
  margin-bottom: var(--bs-space-3);
}

.board-sec-title {
  margin: 0 0 var(--bs-space-2);
  font-weight: 600;
}

.alert-tag {
  margin-right: 4px;
}
</style>
