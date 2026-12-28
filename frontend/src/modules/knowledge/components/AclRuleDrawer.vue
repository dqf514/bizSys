<script setup lang="ts">
/**
 * 统一 ACL 授权规则编辑抽屉（企业文件权限中枢）。
 * - 支持 allow / deny、8 个细粒度能力位、向下继承开关、有效期；
 * - 新建与编辑共用（编辑态锁定目标资源，防止把已有规则误挪到别的对象上）；
 * - 删除走抽屉底部 DangerZone（软删进回收站）。
 */
import { computed, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import RemoteSelect, { type RemoteOption } from '@/components/form/RemoteSelect.vue'
import DangerZone from '@/components/common/DangerZone.vue'
import {
  createAclRule,
  deleteAclRule,
  getKnowledgePermissionOptions,
  lookupAclTargets,
  updateAclRule,
} from '@/api/knowledge'
import type { AclRuleInput, FileHubResourceType, KnowledgePermission } from '@/api/types'

defineOptions({ name: 'AclRuleDrawer' })

const props = withDefaults(
  defineProps<{
    visible: boolean
    rule: KnowledgePermission | null
    presetTarget?: { resourceType: FileHubResourceType; resourceId?: number; resourceKey?: string; label?: string } | null
  }>(),
  { presetTarget: null },
)

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()

const CAP_LIST = ['browse', 'preview', 'download', 'upload', 'edit', 'delete', 'share', 'manage']
type PresetKey = 'read' | 'edit' | 'manage'
const PRESETS: Record<PresetKey, string[]> = {
  read: ['browse', 'preview', 'download'],
  edit: ['browse', 'preview', 'download', 'upload', 'edit'],
  manage: [...CAP_LIST],
}

const saving = ref(false)
const loadingTargets = ref(false)
const targetOptions = ref<{ key: string; label: string; sub?: string }[]>([])

const form = reactive({
  resourceType: 'document' as FileHubResourceType,
  targetKey: '',
  resourceId: 0,
  resourceKey: '',
  subjectType: 'user' as 'user' | 'role' | 'dept',
  subjectId: null as number | null,
  subjectName: '',
  effect: 'allow' as 'allow' | 'deny',
  perm: 'read' as 'read' | 'edit' | 'manage',
  actions: [...PRESETS.read] as string[],
  propagate: 1,
  expireAt: '',
})

const isEdit = computed(() => props.rule != null)
const showPropagate = computed(() => ['space', 'folder', 'path'].includes(form.resourceType))

function buildTargetKey(id: number, rkey: string) {
  return `${id}::${rkey || ''}`
}

async function searchTargets(q: string) {
  if (form.resourceType === 'path') return
  loadingTargets.value = true
  try {
    const res = await lookupAclTargets(
      form.resourceType as 'space' | 'folder' | 'document' | 'attachment',
      q || undefined,
    )
    targetOptions.value = (res.items ?? []).map((x) => ({
      key: buildTargetKey(x.id, x.resourceKey),
      label: x.label,
      sub: x.sub,
    }))
    // 编辑态保证当前目标在选项里
    if (props.rule && form.targetKey && !targetOptions.value.some((o) => o.key === form.targetKey)) {
      targetOptions.value.unshift({
        key: form.targetKey,
        label: props.rule.targetLabel || `${props.rule.resourceType}#${props.rule.resourceId}`,
      })
    }
  } catch {
    targetOptions.value = []
  } finally {
    loadingTargets.value = false
  }
}

function onTargetChange(k: string | number | null) {
  const s = String(k ?? '')
  const [idPart, rkey = ''] = s.split('::')
  form.resourceId = Number(idPart) || 0
  form.resourceKey = rkey
  if (props.rule == null) form.resourceKey = form.resourceKey || ''
}

function onResourceTypeChange() {
  form.resourceId = 0
  form.resourceKey = ''
  form.targetKey = ''
  targetOptions.value = []
  if (form.resourceType !== 'path') void searchTargets('')
}

async function fetchSubjects(q: string): Promise<RemoteOption[]> {
  const rows = await getKnowledgePermissionOptions(form.subjectType, q || undefined)
  const list: RemoteOption[] = (rows ?? []).map((x: Record<string, unknown>) => ({
    id: Number(x.id),
    label: String(x.label ?? x.name ?? x.id),
  }))
  if (form.subjectId && !list.some((o) => Number(o.id) === form.subjectId)) {
    list.unshift({ id: form.subjectId, label: form.subjectName || String(form.subjectId) })
  }
  return list
}

function onSubjectChange(v: number | string | null, opt?: RemoteOption) {
  form.subjectId = v === null || v === undefined ? null : Number(v)
  form.subjectName = opt?.label ?? ''
}

function onSubjectTypeChange() {
  form.subjectId = null
  form.subjectName = ''
}

function presetFor(k: string): string[] {
  return PRESETS[k as PresetKey] ?? PRESETS.read
}

function applyPreset(p: PresetKey) {
  form.perm = p
  form.actions = [...PRESETS[p]]
}

function syncPermFromActions() {
  const set = new Set(form.actions)
  if (CAP_LIST.every((c) => set.has(c))) form.perm = 'manage'
  else if (PRESETS.edit.every((c) => set.has(c)) && form.actions.length === PRESETS.edit.length) form.perm = 'edit'
  else if (PRESETS.read.every((c) => set.has(c)) && form.actions.length === PRESETS.read.length) form.perm = 'read'
}

watch(
  () => [props.visible, props.rule] as const,
  ([vis]) => {
    if (!vis) return
    if (props.rule) {
      const r = props.rule
      form.resourceType = (r.resourceType as FileHubResourceType) || 'document'
      form.resourceId = r.resourceId
      form.resourceKey = r.resourceKey || ''
      form.targetKey = buildTargetKey(r.resourceId, r.resourceKey || '')
      form.subjectType = (r.subjectType as 'user' | 'role' | 'dept') || 'user'
      form.subjectId = r.subjectId
      form.subjectName = r.subjectName || ''
      form.effect = (r.effect as 'allow' | 'deny') || 'allow'
      form.actions = (r.actions && r.actions.length ? r.actions : presetFor(r.perm || 'read')).filter((a) =>
        CAP_LIST.includes(a),
      )
      form.perm = (r.perm as 'read' | 'edit' | 'manage') || 'read'
      form.propagate = r.propagate ?? 1
      form.expireAt = r.expireAt || ''
      targetOptions.value = [
        { key: form.targetKey, label: r.targetLabel || r.resourceType, sub: '' },
      ]
    } else {
      const pre = props.presetTarget
      form.resourceType = pre?.resourceType ?? 'document'
      form.resourceId = pre?.resourceId ?? 0
      form.resourceKey = pre?.resourceKey ?? ''
      form.targetKey = form.resourceId ? buildTargetKey(form.resourceId, form.resourceKey) : ''
      form.subjectType = 'user'
      form.subjectId = null
      form.subjectName = ''
      form.effect = 'allow'
      applyPreset('read')
      form.propagate = 1
      form.expireAt = ''
      if (pre?.label && form.targetKey) {
        targetOptions.value = [{ key: form.targetKey, label: pre.label }]
      } else {
        void searchTargets('')
      }
    }
  },
  { immediate: true },
)

async function save() {
  if (!form.subjectId) {
    ElMessage.warning(t('knowledge.acl.selectSubject'))
    return
  }
  if (form.resourceType === 'path') {
    if (!form.resourceKey.trim()) {
      ElMessage.warning(t('knowledge.acl.targetPath'))
      return
    }
  } else if (!form.resourceId) {
    ElMessage.warning(t('knowledge.acl.selectTarget'))
    return
  }
  saving.value = true
  try {
    const payload: AclRuleInput = {
      resourceType: form.resourceType,
      resourceId: form.resourceType === 'path' ? 0 : form.resourceId,
      resourceKey: form.resourceType === 'path' ? form.resourceKey.trim() : form.resourceKey,
      subjectType: form.subjectType,
      subjectId: form.subjectId,
      subjectName: form.subjectName,
      effect: form.effect,
      perm: form.perm,
      actions: [...form.actions],
      propagate: form.propagate,
      expireAt: form.expireAt || null,
    }
    if (props.rule) await updateAclRule(props.rule.id, payload)
    else await createAclRule(payload)
    ElMessage.success(t('knowledge.acl.saved'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示（94011 重复规则等） */
  } finally {
    saving.value = false
  }
}
</script>

<template>
  <el-drawer
    :model-value="visible"
    :title="isEdit ? t('knowledge.acl.editRule') : t('knowledge.acl.newRule')"
    size="var(--bs-layout-drawer-md)"
    @update:model-value="(v: boolean) => emit('update:visible', v)"
  >
    <el-form label-position="top">
      <el-form-item :label="t('knowledge.acl.resourceType')">
        <el-select v-model="form.resourceType" :disabled="isEdit" style="width: 100%" @change="onResourceTypeChange">
          <el-option :label="t('knowledge.acl.typeSpace')" value="space" />
          <el-option :label="t('knowledge.acl.typeFolder')" value="folder" />
          <el-option :label="t('knowledge.acl.typeDocument')" value="document" />
          <el-option :label="t('knowledge.acl.typeAttachment')" value="attachment" />
          <el-option :label="t('knowledge.acl.typePath')" value="path" />
        </el-select>
      </el-form-item>

      <el-form-item v-if="form.resourceType !== 'path'" :label="t('knowledge.acl.target')">
        <el-select
          v-model="form.targetKey"
          filterable
          remote
          clearable
          :disabled="isEdit"
          :loading="loadingTargets"
          :remote-method="searchTargets"
          :placeholder="t('knowledge.acl.selectTarget')"
          style="width: 100%"
          @visible-change="(v: boolean) => v && !isEdit && searchTargets('')"
          @change="onTargetChange"
        >
          <el-option v-for="opt in targetOptions" :key="opt.key" :label="opt.label" :value="opt.key">
            <div class="target-opt">
              <span>{{ opt.label }}</span>
              <span class="target-sub">{{ opt.sub }}</span>
            </div>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item v-else :label="t('knowledge.acl.targetPath')">
        <el-input
          v-model="form.resourceKey"
          :disabled="isEdit"
          :placeholder="t('knowledge.acl.targetPathPlaceholder')"
          maxlength="500"
        />
        <div class="form-tip">{{ t('knowledge.acl.targetPathTip') }}</div>
      </el-form-item>

      <el-form-item :label="t('knowledge.acl.subjectType')">
        <el-select v-model="form.subjectType" :disabled="isEdit" style="width: 100%" @change="onSubjectTypeChange">
          <el-option :label="t('knowledge.acl.user')" value="user" />
          <el-option :label="t('knowledge.acl.role')" value="role" />
          <el-option :label="t('knowledge.acl.dept')" value="dept" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t('knowledge.acl.subject')">
        <RemoteSelect
          :model-value="form.subjectId"
          :fetch="fetchSubjects"
          :placeholder="t('knowledge.acl.subject')"
          @update:model-value="(v: number | string | null) => { form.subjectId = v === null ? null : Number(v) }"
          @change="onSubjectChange"
        />
      </el-form-item>

      <el-form-item :label="t('knowledge.acl.effect')">
        <el-radio-group v-model="form.effect">
          <el-radio value="allow">{{ t('knowledge.acl.allow') }}</el-radio>
          <el-radio value="deny">{{ t('knowledge.acl.deny') }}</el-radio>
        </el-radio-group>
      </el-form-item>

      <el-form-item :label="t('knowledge.acl.preset')">
        <el-button-group>
          <el-button size="small" @click="applyPreset('read')">{{ t('knowledge.acl.presetRead') }}</el-button>
          <el-button size="small" @click="applyPreset('edit')">{{ t('knowledge.acl.presetEdit') }}</el-button>
          <el-button size="small" @click="applyPreset('manage')">{{ t('knowledge.acl.presetManage') }}</el-button>
        </el-button-group>
      </el-form-item>

      <el-form-item :label="t('knowledge.acl.capabilities')">
        <el-checkbox-group v-model="form.actions" class="caps-grid" @change="syncPermFromActions">
          <el-checkbox v-for="c in CAP_LIST" :key="c" :value="c">{{ t(`knowledge.caps.${c}`) }}</el-checkbox>
        </el-checkbox-group>
      </el-form-item>

      <el-form-item v-if="showPropagate" :label="t('knowledge.acl.propagate')">
        <el-switch :model-value="form.propagate === 1" @update:model-value="form.propagate = $event ? 1 : 0" />
      </el-form-item>

      <el-form-item :label="t('knowledge.acl.expireAt')">
        <el-date-picker
          v-model="form.expireAt"
          type="datetime"
          value-format="YYYY-MM-DD HH:mm:ss"
          clearable
          style="width: 100%"
        />
        <div class="form-tip">{{ t('knowledge.acl.expireTip') }}</div>
      </el-form-item>
    </el-form>

    <DangerZone
      v-if="rule"
      class="drawer-danger"
      :title="rule.targetLabel || `${rule.subjectName} · ${rule.id}`"
      :remove="() => deleteAclRule(rule!.id)"
      @done="emit('update:visible', false); emit('saved')"
    />

    <template #footer>
      <el-button @click="emit('update:visible', false)">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ t('common.action.save') }}</el-button>
    </template>
  </el-drawer>
</template>

<style scoped>
.form-tip {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}

.caps-grid {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  width: 100%;
}

.target-opt {
  display: flex;
  justify-content: space-between;
  gap: var(--bs-space-2);
}

.target-sub {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.drawer-danger {
  margin-top: var(--bs-space-4);
  padding-top: var(--bs-space-3);
  border-top: 1px solid var(--bs-color-border-subtle);
}
</style>
