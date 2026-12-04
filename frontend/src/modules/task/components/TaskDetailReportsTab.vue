<script setup lang="ts">
/** 任务详情「报告」页签：只读报告列表 + 上传入口 + 报告详情抽屉。 */
import { ref } from 'vue'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ReportUploadDialog from '@/modules/report/components/ReportUploadDialog.vue'
import ReportDetailDrawer from '@/modules/report/components/ReportDetailDrawer.vue'
import type { Report } from '@/api/types'

defineOptions({ name: 'TaskDetailReportsTab' })

const props = defineProps<{
  taskId: number
  reports: Report[]
  loading: boolean
}>()

const emit = defineEmits<{
  /** 报告上传成功后触发，外层刷新报告列表与任务详情并通知列表 */
  (e: 'uploaded'): void
}>()

const { t } = useI18n()

/* ---------- 报告（只读列表 + 上传入口） ---------- */
const reportUploadVisible = ref(false)
const reportDetailVisible = ref(false)
const reportDetailId = ref<number | null>(null)

function openReportDetail(row: Report) {
  reportDetailId.value = row.id
  reportDetailVisible.value = true
}

const reportRowActions: ActionItem[] = [{ key: 'detail', tip: 'common.action.detail' }]
</script>

<template>
  <div class="tab-toolbar">
    <el-button v-permission="'report:create'" size="small" type="primary" plain @click="reportUploadVisible = true">
      {{ t('report.report.upload') }}
    </el-button>
  </div>
  <el-table v-loading="props.loading" :data="props.reports" border stripe size="small">
    <el-table-column :label="t('report.report.reportNo')" prop="reportNo" width="150" sortable />
    <el-table-column :label="t('report.report.itemName')" prop="itemName" min-width="140" sortable />
    <el-table-column :label="t('report.report.fileName')" prop="fileName" min-width="160" sortable />
    <el-table-column :label="t('common.form.status')" width="110">
      <template #default="{ row }">
        <StatusTag :status="String(row.status)" i18n-prefix="report.report.status" />
      </template>
    </el-table-column>
    <el-table-column :label="t('report.report.createTime')" prop="createTime" width="160" sortable />
    <el-table-column :label="t('common.action.operate')" width="90" fixed="right" align="center" header-align="center">
      <template #default="{ row }">
        <ActionBar
          :actions="reportRowActions"
          @select="openReportDetail(row)"
        />
      </template>
    </el-table-column>
  </el-table>

  <!-- 报告上传 / 详情 -->
  <ReportUploadDialog v-model="reportUploadVisible" :task-id="props.taskId" @uploaded="emit('uploaded')" />
  <ReportDetailDrawer v-model="reportDetailVisible" :report-id="reportDetailId" />
</template>

<style scoped>
.tab-toolbar {
  display: flex;
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}
</style>
