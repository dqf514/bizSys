<script setup lang="ts">
import { computed, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { FullScreen, Aim } from '@element-plus/icons-vue'
import FlowChainNode from './FlowChainNode.vue'
import FlowChainConnector from './FlowChainConnector.vue'
import {
  buildGraphFromNodes,
  insertNodeAt,
  isFormApproverType,
  isOrgApproverType,
  normalizeNode,
  removeNodeRow,
  validateFlowNodes,
  type FlowNodeRow,
} from './flowModel'
import type {
  FlowApproverType,
  FlowFieldPermission,
  FlowGraphData,
  FlowNodeType,
  OaField,
} from '@/api/types'
import UserSelect, { type UserSelectOption } from '@/components/form/UserSelect.vue'

const props = withDefaults(
  defineProps<{
    nodes: FlowNodeRow[]
    roleOptions: { id: number; name: string; code?: string }[]
    variableKeys?: string[]
    fields?: OaField[]
    deptOptions?: { id: number; name: string }[]
  }>(),
  { variableKeys: () => [], fields: () => [], deptOptions: () => [] },
)
const emit = defineEmits<{ 'update:nodes': [FlowNodeRow[]] }>()
const { t } = useI18n()
const clone = <T>(value: T): T => JSON.parse(JSON.stringify(value)) as T
const fullscreen = ref(false)
const drawerVisible = ref(false)
const drawerTab = ref('assignee')
const current = ref<FlowNodeRow | null>(null)
const APPROVER_TYPES: FlowApproverType[] = [
  'USER', 'ROLE', 'INITIATOR', 'DEPT_LEADER', 'DEPT_LEADER_SPECIFIC', 'PARENT_DEPT_LEADER',
  'SUPERVISOR_CHAIN', 'FORM_USER', 'FORM_ROLE', 'FORM_DEPT_LEADER',
]
const APPROVER_TYPE_KEYS: Record<FlowApproverType, string> = {
  USER: 'admin.flow.approverUser',
  ROLE: 'admin.flow.approverRole',
  INITIATOR: 'admin.flow.approverInitiator',
  DEPT_LEADER: 'admin.flow.approverDeptLeader',
  DEPT_LEADER_SPECIFIC: 'admin.flow.approverSpecificDeptLeader',
  PARENT_DEPT_LEADER: 'admin.flow.approverParentDeptLeader',
  SUPERVISOR_CHAIN: 'admin.flow.approverSupervisorChain',
  FORM_USER: 'admin.flow.approverFormUser',
  FORM_ROLE: 'admin.flow.approverFormRole',
  FORM_DEPT_LEADER: 'admin.flow.approverFormDeptLeader',
}
const PERM_OPTIONS: FlowFieldPermission[] = ['editable', 'viewonly', 'hidden']
const OP_OPTIONS = ['eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'contains', 'between', 'empty', 'not_empty']
const OP_LABELS: Record<string, string> = {
  eq: '==', ne: '!=', gt: '>', gte: '>=', lt: '<', lte: '<=', in: 'in', contains: 'contains',
  between: 'between', empty: 'empty', not_empty: 'not empty',
}
const formFields = computed(() => props.fields.filter((field) => !['divider', 'text_block', 'section_title', 'leave_calendar'].includes(field.type)))
const emailFields = computed(() => formFields.value.filter((field) => field.type === 'email'))

function insertAt(index: number, nodeType: FlowNodeType) {
  const row = normalizeNode({
    seq: index + 1,
    nodeName: t(`admin.flow.defaultName.${nodeType}`),
    nodeType,
    approverType: 'USER',
    approverValue: '',
    branches: nodeType === 'condition' ? [] : null,
  })
  row.signMode = 'or'
  emit('update:nodes', insertNodeAt(props.nodes, index, row))
  openConfig(row)
}

function openConfig(node: FlowNodeRow) {
  current.value = normalizeNode(clone(node))
  current.value.fieldPermissions = { ...(node.fieldPermissions ?? {}) }
  current.value.fieldNodeRequired = { ...(node.fieldNodeRequired ?? {}) }
  current.value.fieldMustModify = { ...(node.fieldMustModify ?? {}) }
  current.value.notificationConfig = clone(node.notificationConfig ?? {})
  for (const field of formFields.value) {
    if (!current.value.fieldPermissions[field.key]) current.value.fieldPermissions[field.key] = 'viewonly'
  }
  drawerTab.value = node.nodeType === 'condition' ? 'condition' : 'assignee'
  drawerVisible.value = true
}

function emitChange() {
  emit('update:nodes', [...props.nodes])
}

function saveConfig() {
  if (!current.value) return
  const original = props.nodes.find((node) => node.seq === current.value!.seq)
  if (original) Object.assign(original, clone(current.value))
  emitChange()
  drawerVisible.value = false
}

function removeNode(node: FlowNodeRow) {
  const next = removeNodeRow(props.nodes, node)
  if (next) emit('update:nodes', next)
  drawerVisible.value = false
}

function removeCurrent() {
  if (current.value) removeNode(current.value)
}

function onApproverTypeChange(node: FlowNodeRow, value: FlowApproverType) {
  node.approverType = value
  node.approverValue = ''
  node.approverName = ''
  if (value === 'SUPERVISOR_CHAIN') node.chainLevels = 0
}

function approverIds(node: FlowNodeRow): string[] {
  return String(node.approverValue ?? '').split(',').map((value) => value.trim()).filter(Boolean)
}

function onApproverValueChange(node: FlowNodeRow, ids: (number | string)[]) {
  node.approverValue = ids.join(',')
  node.approverName = ids
    .map((id) => props.roleOptions.find((item) => String(item.id) === String(id))?.name ?? '')
    .filter(Boolean)
    .join(',')
}

/** 选人节点（USER）的已选 id 列表（approverValue 是逗号分隔的 id 串） */
function userApproverIds(node: FlowNodeRow): number[] {
  return approverIds(node)
    .map((value) => Number(value))
    .filter((value) => Number.isFinite(value))
}

function onUserApproversChange(
  node: FlowNodeRow,
  v: number | number[] | null,
  opt?: UserSelectOption | UserSelectOption[],
) {
  const ids = Array.isArray(v) ? v : v === null ? [] : [v]
  const chosen = Array.isArray(opt) ? opt : opt ? [opt] : []
  node.approverValue = ids.join(',')
  node.approverName = chosen
    .map((o) => o.label)
    .filter(Boolean)
    .join(',')
}

function onFormVariableChange(node: FlowNodeRow, key: string) {
  node.approverValue = key
  node.approverName = key
}

function onFallbackRoleChange(node: FlowNodeRow, codes: string[]) {
  node.approverValue = codes.join(',')
  node.approverName = codes.map((code) => props.roleOptions.find((item) => (item.code ?? String(item.id)) === code)?.name ?? '').filter(Boolean).join(',')
}

function onDeptChange(node: FlowNodeRow, id: number | string) {
  node.approverValue = String(id ?? '')
  node.approverName = props.deptOptions.find((dept) => String(dept.id) === String(id))?.name ?? ''
}

function addBranch(node: FlowNodeRow) {
  const first = formFields.value[0]
  node.branches = [
    ...(node.branches ?? []),
    { expr: { field: first?.key ?? '', op: first && ['number', 'money', 'plain_amount'].includes(first.type) ? 'gt' : 'eq', value: '' }, targetSeq: node.seq < props.nodes.length ? node.seq + 1 : 0 },
  ]
}

function removeBranch(node: FlowNodeRow, index: number) {
  node.branches?.splice(index, 1)
}

function targetOptions(excludeSeq: number) {
  return props.nodes.filter((node) => node.seq !== excludeSeq)
}

function targetName(seq: number): string {
  const target = props.nodes.find((node) => node.seq === seq)
  return target ? `${target.seq}. ${target.nodeName}` : ''
}

function fieldOf(key: string): OaField | undefined {
  return formFields.value.find((field) => field.key === key)
}

function branchNeedsValue(op: string): boolean {
  return !['empty', 'not_empty'].includes(op)
}

function branchNeedsRange(op: string): boolean {
  return op === 'between'
}

function setAllPerm(mode: FlowFieldPermission) {
  if (!current.value) return
  for (const field of formFields.value) {
    current.value.fieldPermissions![field.key] = mode
    if (mode !== 'editable') {
      delete current.value.fieldNodeRequired![field.key]
      delete current.value.fieldMustModify![field.key]
    }
  }
}

function emailConfig(node: FlowNodeRow) {
  if (!node.notificationConfig) node.notificationConfig = {}
  if (!node.notificationConfig.sendEmail) {
    node.notificationConfig.sendEmail = { enabled: false, trigger: 'on_enter', recipient_type: 'org_user', user_ids: [], subject: '', body: '' }
  }
  return node.notificationConfig.sendEmail
}

function applicantConfig(node: FlowNodeRow) {
  if (!node.notificationConfig) node.notificationConfig = {}
  if (!node.notificationConfig.notifyApplicantOnEnter) {
    node.notificationConfig.notifyApplicantOnEnter = { enabled: false, subject: '', body: '' }
  }
  return node.notificationConfig.notifyApplicantOnEnter
}

function validate(): string[] {
  return validateFlowNodes(props.nodes)
}

function exportGraph(): FlowGraphData {
  return buildGraphFromNodes(props.nodes)
}

defineExpose({ validate, exportGraph })
</script>

<template>
  <div class="chain-designer" :class="{ 'is-fullscreen': fullscreen }">
    <div class="chain-toolbar">
      <span class="chain-hint">{{ t('admin.flow.chainHint') }}</span>
      <el-button :icon="fullscreen ? Aim : FullScreen" @click="fullscreen = !fullscreen">
        {{ fullscreen ? t('admin.flow.exitFullscreen') : t('admin.flow.fullscreen') }}
      </el-button>
    </div>
    <div class="chain-scroll">
      <div class="chain-canvas">
        <div class="chain-terminal">{{ t('admin.flow.start') }}</div>
        <FlowChainConnector @add="insertAt(0, $event)" />
        <template v-for="(node, index) in props.nodes" :key="node.seq">
          <FlowChainNode :node="node" @edit="openConfig(node)" @remove="removeNode(node)" />
          <div v-if="node.nodeType === 'condition'" class="branch-lanes">
            <div v-for="(branch, branchIndex) in node.branches ?? []" :key="branchIndex" class="lane" @click="openConfig(node)">
              <span class="lane-badge">{{ t('admin.flow.branchN', { n: branchIndex + 1 }) }}</span>
              <span class="lane-expr">{{ branch.expr.field || '?' }} {{ OP_LABELS[branch.expr.op] ?? branch.expr.op }} {{ String(branch.expr.value ?? '') }}</span>
              <span>→</span>
              <span class="lane-target" :class="{ unset: !targetName(branch.targetSeq) }">{{ targetName(branch.targetSeq) || t('admin.flow.targetUnset') }}</span>
            </div>
            <div class="lane is-default" @click="openConfig(node)">
              <span class="lane-badge is-default">{{ t('admin.flow.defaultBranch') }}</span>
              <span>→</span>
              <span class="lane-target" :class="{ unset: !node.defaultSeq }">{{ node.defaultSeq ? targetName(node.defaultSeq) : t('admin.flow.defaultNone') }}</span>
            </div>
            <el-button size="small" plain type="primary" class="lane-add" @click="addBranch(node)">{{ t('admin.flow.addBranch') }}</el-button>
          </div>
          <FlowChainConnector @add="insertAt(index + 1, $event)" />
        </template>
        <div class="chain-terminal">{{ t('admin.flow.end') }}</div>
      </div>
    </div>

    <el-drawer
      v-model="drawerVisible"
      :title="current ? t(`admin.flow.nodeType.${current.nodeType}`) : ''"
      size="var(--bs-layout-drawer-md)"
      append-to-body
      destroy-on-close
    >
      <template v-if="current">
        <el-tabs v-model="drawerTab">
          <el-tab-pane v-if="current.nodeType !== 'condition'" :label="t('admin.flow.tabAssignee')" name="assignee">
            <el-form label-position="top">
              <el-form-item :label="t('admin.flow.nodeName')"><el-input v-model="current.nodeName" /></el-form-item>
              <el-form-item v-if="current.nodeType === 'approval'" :label="t('admin.flow.signMode.label')">
                <el-radio-group v-model="current.signMode">
                  <el-radio-button value="or">{{ t('admin.flow.signMode.or') }}</el-radio-button>
                  <el-radio-button value="and">{{ t('admin.flow.signMode.and') }}</el-radio-button>
                  <el-radio-button value="sequential">{{ t('admin.flow.signMode.sequential') }}</el-radio-button>
                </el-radio-group>
              </el-form-item>
              <el-form-item :label="t('admin.flow.approverType')">
                <el-radio-group :model-value="current.approverType" class="approver-type-group" @update:model-value="onApproverTypeChange(current, $event as FlowApproverType)">
                  <el-radio v-for="type in APPROVER_TYPES" :key="type" :value="type">{{ t(APPROVER_TYPE_KEYS[type]) }}</el-radio>
                </el-radio-group>
              </el-form-item>
              <el-form-item v-if="current.approverType === 'SUPERVISOR_CHAIN'" :label="t('admin.flow.chainLevels')">
                <el-input-number v-model="current.chainLevels" :min="0" :max="20" />
                <div class="field-tip">{{ t('admin.flow.chainLevelsTip') }}</div>
              </el-form-item>
              <el-form-item v-if="isFormApproverType(current.approverType)" :label="t('admin.flow.formVariable')">
                <el-select :model-value="String(current.approverValue ?? '')" filterable allow-create default-first-option clearable @update:model-value="onFormVariableChange(current, String($event ?? ''))">
                  <el-option v-for="key in variableKeys" :key="key" :value="key" :label="key" />
                </el-select>
                <div class="field-tip">{{ t('admin.flow.formVariableTip') }}</div>
              </el-form-item>
              <el-form-item v-else-if="current.approverType === 'DEPT_LEADER_SPECIFIC'" :label="t('admin.flow.selectDept')">
                <el-select :model-value="String(current.approverValue ?? '')" filterable @update:model-value="onDeptChange(current, $event as number)">
                  <el-option v-for="dept in deptOptions" :key="dept.id" :value="String(dept.id)" :label="dept.name" />
                </el-select>
              </el-form-item>
              <el-form-item v-else-if="isOrgApproverType(current.approverType)" :label="t('admin.flow.orgFallbackRole')">
                <el-select :model-value="approverIds(current)" multiple filterable clearable collapse-tags @update:model-value="onFallbackRoleChange(current, $event as string[])">
                  <el-option v-for="role in roleOptions" :key="role.id" :value="role.code ?? String(role.id)" :label="role.name" />
                </el-select>
                <div class="field-tip">{{ t('admin.flow.orgFallbackTip') }}</div>
              </el-form-item>
              <el-form-item v-else-if="current.approverType === 'ROLE'" :label="current.nodeType === 'cc' ? t('admin.flow.selectCc') : current.nodeType === 'executor' ? t('admin.flow.selectExecutor') : t('admin.flow.selectApprover')">
                <el-select :model-value="approverIds(current)" multiple filterable collapse-tags collapse-tags-tooltip @update:model-value="onApproverValueChange(current, $event as (number | string)[])">
                  <el-option v-for="option in roleOptions" :key="option.id" :value="String(option.id)" :label="option.name" />
                </el-select>
              </el-form-item>
              <el-form-item v-else-if="current.approverType !== 'INITIATOR'" :label="current.nodeType === 'cc' ? t('admin.flow.selectCc') : current.nodeType === 'executor' ? t('admin.flow.selectExecutor') : t('admin.flow.selectApprover')">
                <UserSelect
                  :model-value="userApproverIds(current)"
                  multiple
                  :placeholder="t('admin.flow.selectApprover')"
                  @change="(v, opt) => onUserApproversChange(current!, v, opt)"
                />
              </el-form-item>
            </el-form>
          </el-tab-pane>

          <el-tab-pane v-if="current.nodeType === 'condition'" :label="t('admin.flow.tabCondition')" name="condition">
            <el-form label-position="top">
              <el-form-item :label="t('admin.flow.nodeName')"><el-input v-model="current.nodeName" /></el-form-item>
              <el-form-item :label="t('admin.flow.branches')">
                <div class="branch-list">
                  <div v-for="(branch, index) in current.branches ?? []" :key="index" class="branch-row">
                    <div class="branch-row-head">
                      <span>{{ t('admin.flow.branchN', { n: index + 1 }) }}</span>
                      <el-button link type="danger" @click="removeBranch(current, index)">{{ t('common.action.delete') }}</el-button>
                    </div>
                    <div class="branch-expr-row">
                      <el-select v-model="branch.expr.field" filterable :placeholder="t('admin.flow.branchField')" @update:model-value="branch.expr.value = ''">
                        <el-option v-for="field in formFields" :key="field.key" :value="field.key" :label="`${field.label} (${field.key})`" />
                      </el-select>
                      <el-select v-model="branch.expr.op" class="branch-op">
                        <el-option v-for="op in OP_OPTIONS" :key="op" :value="op" :label="t(`oa.design.condOp.${op}`)" />
                      </el-select>
                    </div>
                    <el-select v-if="branchNeedsValue(branch.expr.op) && ['select', 'radio'].includes(fieldOf(branch.expr.field)?.type ?? '')" v-model="branch.expr.value">
                      <el-option v-for="option in fieldOf(branch.expr.field)?.options ?? []" :key="option" :value="option" :label="option" />
                    </el-select>
                    <el-switch v-else-if="branchNeedsValue(branch.expr.op) && fieldOf(branch.expr.field)?.type === 'switch'" v-model="branch.expr.value" />
                    <el-input-number v-else-if="branchNeedsValue(branch.expr.op) && ['number', 'money', 'plain_amount'].includes(fieldOf(branch.expr.field)?.type ?? '')" v-model="branch.expr.value" />
                    <el-input v-else-if="branchNeedsValue(branch.expr.op)" v-model="branch.expr.value" :placeholder="branchNeedsRange(branch.expr.op) ? t('oa.design.condMultiValues') : t('admin.flow.branchValue')" />
                    <el-select v-model="branch.targetSeq" :placeholder="t('admin.flow.branchTarget')">
                      <el-option v-for="target in targetOptions(current.seq)" :key="target.seq" :value="target.seq" :label="`${target.seq}. ${target.nodeName}`" />
                    </el-select>
                  </div>
                  <el-button plain type="primary" @click="addBranch(current)">{{ t('admin.flow.addBranch') }}</el-button>
                </div>
              </el-form-item>
              <el-form-item :label="t('admin.flow.defaultSeq')">
                <el-select :model-value="current.defaultSeq ?? 0" clearable @update:model-value="current.defaultSeq = Number($event) || null">
                  <el-option :label="t('admin.flow.defaultNone')" :value="0" />
                  <el-option v-for="target in targetOptions(current.seq)" :key="target.seq" :value="target.seq" :label="`${target.seq}. ${target.nodeName}`" />
                </el-select>
              </el-form-item>
            </el-form>
          </el-tab-pane>

          <el-tab-pane v-if="current.nodeType === 'approval' || current.nodeType === 'executor'" :label="t('admin.flow.tabPermissions')" name="permissions">
            <div class="perm-toolbar">
              <span class="field-tip">{{ t('admin.flow.permTip') }}</span>
              <el-button size="small" @click="setAllPerm('viewonly')">{{ t('admin.flow.permAllRead') }}</el-button>
              <el-button size="small" @click="setAllPerm('editable')">{{ t('admin.flow.permAllEdit') }}</el-button>
            </div>
            <el-table :data="formFields" row-key="key" size="small" max-height="480">
              <el-table-column :label="t('admin.flow.permField')" min-width="130">
                <template #default="{ row }">{{ row.label }}<div class="field-tip">{{ row.key }}</div></template>
              </el-table-column>
              <el-table-column :label="t('admin.flow.permMode')" width="240">
                <template #default="{ row }">
                  <el-radio-group v-model="current!.fieldPermissions![row.key]" size="small">
                    <el-radio-button v-for="mode in PERM_OPTIONS" :key="mode" :value="mode">{{ t(`admin.flow.perm.${mode}`) }}</el-radio-button>
                  </el-radio-group>
                </template>
              </el-table-column>
              <el-table-column :label="t('admin.flow.permRequired')" width="72" align="center">
                <template #default="{ row }"><el-checkbox v-model="current!.fieldNodeRequired![row.key]" :disabled="current!.fieldPermissions![row.key] !== 'editable'" /></template>
              </el-table-column>
              <el-table-column :label="t('admin.flow.permModify')" width="72" align="center">
                <template #default="{ row }"><el-checkbox v-model="current!.fieldMustModify![row.key]" :disabled="current!.fieldPermissions![row.key] !== 'editable'" /></template>
              </el-table-column>
            </el-table>
          </el-tab-pane>

          <el-tab-pane v-if="current.nodeType !== 'condition'" :label="t('admin.flow.tabNotifications')" name="notifications">
            <el-form label-position="top">
              <el-form-item :label="t('admin.flow.emailEnable')"><el-switch v-model="emailConfig(current).enabled" /></el-form-item>
              <template v-if="emailConfig(current).enabled">
                <el-form-item :label="t('admin.flow.emailTrigger')">
                  <el-radio-group v-model="emailConfig(current).trigger">
                    <el-radio-button value="on_enter">{{ t('admin.flow.emailOnEnter') }}</el-radio-button>
                    <el-radio-button value="on_complete">{{ t('admin.flow.emailOnComplete') }}</el-radio-button>
                  </el-radio-group>
                </el-form-item>
                <el-form-item :label="t('admin.flow.emailRecipientType')">
                  <el-radio-group v-model="emailConfig(current).recipient_type">
                    <el-radio value="org_user">{{ t('admin.flow.emailOrgUser') }}</el-radio>
                    <el-radio value="form_field">{{ t('admin.flow.emailFormField') }}</el-radio>
                  </el-radio-group>
                </el-form-item>
                <el-form-item v-if="emailConfig(current).recipient_type === 'org_user'" :label="t('admin.flow.emailUsers')">
                  <UserSelect v-model="emailConfig(current).user_ids" multiple />
                </el-form-item>
                <el-form-item v-else :label="t('admin.flow.emailField')">
                  <el-select v-model="emailConfig(current).field_key" filterable>
                    <el-option v-for="field in emailFields" :key="field.key" :value="field.key" :label="field.label" />
                  </el-select>
                </el-form-item>
                <el-form-item :label="t('admin.flow.emailSubject')"><el-input v-model="emailConfig(current).subject" /></el-form-item>
                <el-form-item :label="t('admin.flow.emailBody')"><el-input v-model="emailConfig(current).body" type="textarea" :rows="5" /></el-form-item>
              </template>
              <template v-if="current.nodeType === 'executor'">
                <el-divider />
                <el-form-item :label="t('admin.flow.notifyApplicant')"><el-switch v-model="applicantConfig(current).enabled" /></el-form-item>
                <template v-if="applicantConfig(current).enabled">
                  <el-form-item :label="t('admin.flow.emailSubject')"><el-input v-model="applicantConfig(current).subject" /></el-form-item>
                  <el-form-item :label="t('admin.flow.emailBody')"><el-input v-model="applicantConfig(current).body" type="textarea" :rows="5" /></el-form-item>
                </template>
              </template>
            </el-form>
          </el-tab-pane>
        </el-tabs>
      </template>
      <template #footer>
        <div class="drawer-footer">
          <el-button type="danger" plain @click="removeCurrent">{{ t('admin.flow.deleteNode') }}</el-button>
          <el-button type="primary" @click="saveConfig">{{ t('common.action.ok') }}</el-button>
        </div>
      </template>
    </el-drawer>
  </div>
</template>

<style scoped>
.chain-designer {
  display: flex;
  flex-direction: column;
  width: 100%;
  gap: var(--bs-space-2);
}

.chain-designer.is-fullscreen {
  position: fixed;
  inset: 0;
  z-index: 1100;
  padding: var(--bs-space-4);
  background: var(--bs-color-bg-app);
}

.chain-toolbar,
.perm-toolbar,
.drawer-footer {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.chain-hint,
.field-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.chain-scroll {
  flex: 1;
  min-height: 420px;
  overflow: auto;
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-fill-lighter);
}

.chain-canvas {
  display: flex;
  flex-direction: column;
  align-items: center;
  min-width: min-content;
  padding: var(--bs-space-4);
}

.chain-terminal {
  width: 220px;
  padding: var(--bs-space-2) 0;
  border: 1px dashed var(--bs-color-border-strong);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-fill-light);
  color: var(--bs-color-fg-secondary);
  text-align: center;
  font-weight: 600;
}

.branch-lanes {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  width: 100%;
  max-width: 560px;
  margin: var(--bs-space-2) 0;
  padding: var(--bs-space-3);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
  background: var(--bs-color-bg-surface);
}

.lane {
  display: flex;
  align-items: center;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2);
  border-left: 3px solid var(--bs-color-semantic-warning);
  border-radius: var(--bs-radius-md);
  background: var(--bs-color-fill-lighter);
  cursor: pointer;
  font-size: var(--bs-typography-font-size-xs);
}

.lane.is-default {
  border-left-color: var(--bs-color-brand-primary);
}

.lane-badge {
  flex: none;
  padding: 1px 8px;
  border-radius: var(--bs-radius-sm);
  background: var(--bs-color-semantic-warning);
  color: var(--bs-color-fg-inverse);
}

.lane-badge.is-default {
  background: var(--bs-color-brand-primary);
}

.lane-expr {
  flex: 1;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.lane-target.unset {
  color: var(--bs-color-semantic-danger);
}

.lane-add {
  align-self: flex-start;
}

.approver-type-group {
  display: flex;
  flex-direction: column;
  align-items: flex-start;
  gap: var(--bs-space-1);
}

.branch-list {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  width: 100%;
}

.branch-row {
  display: flex;
  flex-direction: column;
  gap: var(--bs-space-2);
  padding: var(--bs-space-2);
  border: 1px dashed var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md);
}

.branch-row-head,
.branch-expr-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.branch-expr-row > :first-child {
  flex: 1;
}

.branch-op {
  width: 130px;
  flex: none;
}

.perm-toolbar {
  justify-content: flex-end;
  margin-bottom: var(--bs-space-2);
}

.perm-toolbar .field-tip {
  flex: 1;
}
</style>
