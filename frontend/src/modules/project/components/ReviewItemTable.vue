<script setup lang="ts">
/**
 * 评审意见表（模型中心 0.35.0）—— 评审详情页内的子表。
 *
 * 闭环口径：**关闭意见必须填关闭证据**（这是「意见闭环」的判定依据），
 * 所以关闭不走 ActionBar 的二次确认，而是弹一个必填证据的对话框。
 *
 * `readonly`（评审轮次已关闭）时不再提供新增 / 编辑 / 关闭 / 重新打开 —— 服务端同样拒绝（99113）。
 */
import { computed, reactive } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import ResponsiveTable from '@/components/common/ResponsiveTable.vue'
import type { ListColumn } from '@/components/list/types'
import { useRowBusy } from '@/composables/useRowBusy'
import {
  closeReviewItem,
  createReviewItem,
  deleteReviewItem,
  reopenReviewItem,
  updateReviewItem,
} from '@/api/project'
import type { ProjectReviewItem } from '@/api/types'

defineOptions({ name: 'ReviewItemTable' })

const props = withDefaults(
  defineProps<{
    reviewId: number
    items: ProjectReviewItem[]
    loading?: boolean
    /** 评审轮次已关闭 → 意见是证据，不再允许变更 */
    readonly?: boolean
  }>(),
  { loading: false, readonly: false },
)

const emit = defineEmits<{
  (e: 'changed'): void
}>()

const { t } = useI18n()
const busy = useRowBusy()

const columns: ListColumn[] = [
  { prop: 'partLocation', labelKey: 'project.reviewItem.partLocation', width: 120 },
  { prop: 'viewName', labelKey: 'project.reviewItem.viewName', width: 110 },
  { prop: 'description', labelKey: 'project.reviewItem.description', minWidth: 220 },
  { prop: 'ownerName', labelKey: 'project.reviewItem.ownerName', width: 110 },
  { prop: 'dueDate', labelKey: 'project.reviewItem.dueDate', width: 120 },
  { prop: 'status', labelKey: 'common.form.status', width: 90 },
  { prop: 'closeEvidence', labelKey: 'project.reviewItem.closeEvidence', minWidth: 180 },
  { prop: '__operate', labelKey: 'common.action.operate', width: 120, fixed: 'right', align: 'center' },
]

function itemActions(row: ProjectReviewItem): ActionItem[] {
  if (props.readonly) return []
  if (row.status === 'closed') {
    return [
      {
        key: 'reopen',
        tip: 'project.reviewItem.reopen',
        perm: 'project:reviewItem:close',
        loading: busy.isBusy(row.id),
      },
    ]
  }
  return [
    { key: 'edit', tip: 'common.action.edit', perm: 'project:reviewItem:edit' },
    { key: 'close', tip: 'project.reviewItem.close', perm: 'project:reviewItem:close' },
    {
      key: 'delete',
      tip: 'common.action.delete',
      perm: 'project:reviewItem:delete',
      danger: true,
      dangerRequest: () => ({
        title: row.description || row.viewName || String(row.id),
        remove: () => deleteReviewItem(row.id),
        onDone: () => emit('changed'),
      }),
    },
  ]
}

/* ---------------- 新增 / 编辑 ---------------- */

const dialog = reactive({ visible: false, loading: false, id: 0 })
const form = reactive({
  partLocation: '',
  viewName: '',
  description: '',
  ownerName: '',
  dueDate: '',
})

function openCreate() {
  dialog.id = 0
  form.partLocation = ''
  form.viewName = ''
  form.description = ''
  form.ownerName = ''
  form.dueDate = ''
  dialog.visible = true
}

function openEdit(row: ProjectReviewItem) {
  dialog.id = row.id
  form.partLocation = row.partLocation
  form.viewName = row.viewName
  form.description = row.description
  form.ownerName = row.ownerName
  form.dueDate = row.dueDate
  dialog.visible = true
}

async function save() {
  if (!form.description.trim()) {
    ElMessage.warning(t('project.reviewItem.descriptionRequired'))
    return
  }
  dialog.loading = true
  const payload = {
    partLocation: form.partLocation,
    viewName: form.viewName,
    description: form.description,
    ownerName: form.ownerName,
    dueDate: form.dueDate || undefined,
  }
  try {
    if (dialog.id) {
      await updateReviewItem(dialog.id, payload)
    } else {
      await createReviewItem(props.reviewId, payload)
    }
    ElMessage.success(t('common.message.saveSuccess'))
    dialog.visible = false
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    dialog.loading = false
  }
}

/* ---------------- 关闭（必须填关闭证据）---------------- */

const closeDialog = reactive({ visible: false, loading: false, id: 0, evidence: '' })

function openClose(row: ProjectReviewItem) {
  closeDialog.id = row.id
  closeDialog.evidence = ''
  closeDialog.visible = true
}

async function confirmClose() {
  if (!closeDialog.evidence.trim()) {
    ElMessage.warning(t('project.reviewItem.evidenceRequired'))
    return
  }
  closeDialog.loading = true
  try {
    await closeReviewItem(closeDialog.id, closeDialog.evidence.trim())
    ElMessage.success(t('common.message.operationSuccess'))
    closeDialog.visible = false
    emit('changed')
  } catch {
    /* http notifies */
  } finally {
    closeDialog.loading = false
  }
}

async function onAction(key: string, row: ProjectReviewItem) {
  if (key === 'edit') {
    openEdit(row)
    return
  }
  if (key === 'close') {
    openClose(row)
    return
  }
  try {
    await busy.run(row.id, async () => {
      if (key === 'delete') {
        await deleteReviewItem(row.id)
        ElMessage.success(t('common.message.deleteSuccess'))
      } else if (key === 'reopen') {
        await reopenReviewItem(row.id)
        ElMessage.success(t('common.message.operationSuccess'))
      }
      emit('changed')
    })
  } catch {
    /* http notifies */
  }
}

const openCount = computed(() => props.items.filter((i) => i.status !== 'closed').length)

/** 未走专用模板的列按 prop 取原值（接口没有索引签名，统一收口成一次 Reflect 取值） */
function cellOf(row: ProjectReviewItem, prop: string): unknown {
  return Reflect.get(row, prop)
}
</script>

<template>
  <div class="review-items">
    <div class="review-items-head">
      <span class="review-items-title">
        {{ t('project.reviewItem.title') }}
        <span class="review-items-count">
          {{ t('project.reviewItem.count', { total: props.items.length, open: openCount }) }}
        </span>
      </span>
      <el-button
        v-if="!props.readonly"
        v-permission="'project:reviewItem:create'"
        size="small"
        type="primary"
        @click="openCreate"
      >
        {{ t('project.reviewItem.create') }}
      </el-button>
    </div>

    <el-alert
      v-if="props.readonly"
      :title="t('project.reviewItem.closedHint')"
      type="info"
      :closable="false"
      class="review-items-hint"
    />

    <ResponsiveTable :columns="columns" :data="props.items" :loading="props.loading" :show-pagination="false">
      <template #cell="{ row, col }">
        <template v-if="col.prop === 'status'">
          <el-tag size="small" effect="light" round :type="row.status === 'closed' ? 'success' : 'warning'">
            {{ row.status === 'closed' ? t('project.reviewItem.status.closed') : t('project.reviewItem.status.open') }}
          </el-tag>
        </template>
        <template v-else-if="col.prop === '__operate'">
          <ActionBar
            v-if="itemActions(row).length"
            :actions="itemActions(row)"
            @select="(k) => onAction(k, row)"
          />
          <span v-else>-</span>
        </template>
        <span v-else>{{ cellOf(row, col.prop) || '-' }}</span>
      </template>
    </ResponsiveTable>

    <!-- 新增 / 编辑意见 -->
    <el-dialog
      v-model="dialog.visible"
      :title="dialog.id ? t('project.reviewItem.edit') : t('project.reviewItem.create')"
      width="var(--bs-layout-dialog-md)"
      append-to-body
    >
      <el-form :model="form" label-width="110px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="t('project.reviewItem.partLocation')">
              <el-input v-model="form.partLocation" maxlength="128" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="t('project.reviewItem.viewName')">
              <el-input v-model="form.viewName" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="t('project.reviewItem.description')">
              <el-input v-model="form.description" type="textarea" :rows="3" maxlength="4000" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="t('project.reviewItem.ownerName')">
              <el-input v-model="form.ownerName" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="t('project.reviewItem.dueDate')">
              <el-date-picker v-model="form.dueDate" type="date" value-format="YYYY-MM-DD" style="width: 100%" />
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

    <!-- 关闭意见：必须填关闭证据 -->
    <el-dialog
      v-model="closeDialog.visible"
      :title="t('project.reviewItem.close')"
      width="var(--bs-layout-dialog-sm)"
      append-to-body
    >
      <el-alert
        :title="t('project.reviewItem.evidenceHint')"
        type="warning"
        :closable="false"
        class="review-items-hint"
      />
      <el-form :model="closeDialog" label-position="top">
        <el-form-item :label="t('project.reviewItem.closeEvidence')">
          <el-input v-model="closeDialog.evidence" type="textarea" :rows="3" maxlength="500" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="closeDialog.visible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="primary" :loading="closeDialog.loading" @click="confirmClose">
          {{ t('common.action.confirm') }}
        </el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
.review-items {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
}

.review-items-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.review-items-title {
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.review-items-count {
  margin-left: var(--bs-space-2);
  font-weight: 400;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.review-items-hint {
  margin-bottom: var(--bs-space-2);
}
</style>
