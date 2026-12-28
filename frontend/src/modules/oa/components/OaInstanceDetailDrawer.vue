<script setup lang="ts">
/** OA 单据详情抽屉（我的申请 / 新申请右侧「最近提交」共用）：只读表单 + 流程图 + 时间线 + 撤回。 */
import { ref, watch } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import StatusTag from '@/components/common/StatusTag.vue'
import ApprovalTimeline from '@/components/approval/ApprovalTimeline.vue'
import FlowGraphViewer from '@/components/flow/FlowGraphViewer.vue'
import FormRenderer from '@/modules/oa/components/FormRenderer.vue'
import { getOaInstance, withdrawOaInstance } from '@/api/oa'
import { getInstance } from '@/api/approval'
import type { FlowGraphData, OaInstanceDetail } from '@/api/types'

defineOptions({ name: 'OaInstanceDetailDrawer' })

const props = withDefaults(
  defineProps<{
    visible?: boolean
    instanceId?: number | null
  }>(),
  { visible: false, instanceId: null },
)

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'changed'): void
}>()

const { t } = useI18n()

const detail = ref<OaInstanceDetail | null>(null)
const processGraph = ref<FlowGraphData | null>(null)
const currentSeqs = ref<number[]>([])
const detailLoading = ref(false)
const withdrawing = ref(false)

async function loadDetail(id: number) {
  detail.value = null
  processGraph.value = null
  currentSeqs.value = []
  detailLoading.value = true
  try {
    detail.value = await getOaInstance(id)
    if (detail.value.flowInstanceId) {
      try {
        const inst = await getInstance(detail.value.flowInstanceId)
        processGraph.value = inst.processGraph ?? null
        currentSeqs.value = inst.currentNodeIds ?? []
      } catch {
        processGraph.value = null
      }
    }
  } catch {
    /* http notifies */
  } finally {
    detailLoading.value = false
  }
}

watch(
  () => [props.visible, props.instanceId] as const,
  ([vis, id]) => {
    if (vis && id) void loadDetail(id)
  },
)

async function doWithdraw() {
  if (!detail.value) return
  try {
    await ElMessageBox.confirm(t('oa.my.withdrawConfirm'), t('common.action.confirm'), { type: 'warning' })
  } catch {
    return
  }
  withdrawing.value = true
  try {
    await withdrawOaInstance(detail.value.id)
    ElMessage.success(t('oa.my.withdrawDone'))
    emit('update:visible', false)
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    withdrawing.value = false
  }
}
</script>

<template>
  <el-drawer
    :model-value="visible"
    :title="detail ? `${detail.displayNo} ${detail.formName}` : ''"
    size="var(--bs-layout-drawer-md)"
    append-to-body
    @update:model-value="(v: boolean) => emit('update:visible', v)"
  >
    <div v-if="detail" v-loading="detailLoading" class="drawer-body">
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="t('oa.my.displayNo')">{{ detail.displayNo }}</el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.status')">
          <StatusTag :status="detail.status" i18n-prefix="oa.status" />
        </el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.createTime')">{{ detail.createTime }}</el-descriptions-item>
        <el-descriptions-item :label="t('oa.my.pendingNames')">{{ detail.pendingNames || '-' }}</el-descriptions-item>
      </el-descriptions>

      <div class="section-title">{{ t('oa.my.formData') }}</div>
      <FormRenderer :fields="detail.schema?.fields ?? []" :sections="detail.schema?.sections ?? []" :model-value="detail.formData" disabled />

      <template v-if="processGraph?.nodes?.length">
        <div class="section-title">{{ t('approval.approval.flowGraph') }}</div>
        <FlowGraphViewer :graph="processGraph" :current-seqs="currentSeqs" />
      </template>

      <div class="section-title">{{ t('approval.approval.timeline') }}</div>
      <ApprovalTimeline :records="detail.timeline" :loading="detailLoading" />

      <div v-if="detail.status === 'running'" class="drawer-actions">
        <el-button type="warning" :loading="withdrawing" @click="doWithdraw">{{ t('oa.my.withdraw') }}</el-button>
      </div>
    </div>
  </el-drawer>
</template>

<style scoped>
.drawer-body {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-3);
}

.section-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.drawer-actions {
  display: flex;
  justify-content: flex-end;
}
</style>
