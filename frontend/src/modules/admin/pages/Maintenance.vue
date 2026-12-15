<script setup lang="ts">
import { computed, onMounted, onUnmounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { useRouter } from 'vue-router'
import PageHeader from '@/components/common/PageHeader.vue'
import {
  deleteBackup,
  downloadBackup,
  downloadBackupFiles,
  getMaintenanceSettings,
  listBackups,
  purgeData,
  retimeLookup,
  retimeRecord,
  runBackup,
  sendPurgeCode,
  updateMaintenanceSettings,
  verifyBackup,
  type BackupFile,
  type BackupVerifyResult,
  type RetimeLookupResult,
} from '@/api/maintenance'
import { useAuthStore } from '@/stores/auth'
import { useBrandingStore } from '@/stores/branding'
import ActionBar, { type ActionItem } from '@/components/list/ActionBar.vue'
import StepUpDialog from '@/modules/auth/components/StepUpDialog.vue'

/**
 * 组件名必须与路由 `componentName` 一致。
 *
 * 路由从 `componentKey="admin/Maintenance"` 推出 `componentName='Maintenance'`，
 * `TabWorkspace` 的 `:include` 按组件自身 name 匹配 —— 此前写成 `AdminMaintenance`
 * 让本页 KeepAlive 永久失效，切回标签丢表单与滚动位置（全仓唯一一处不匹配）。
 */
defineOptions({ name: 'Maintenance' })

const { t } = useI18n()
const router = useRouter()
const auth = useAuthStore()
const branding = useBrandingStore()

/* ---------- step-up 二次验证（备份下载属敏感操作，后端强制要求） ---------- */
const stepUpRef = ref<InstanceType<typeof StepUpDialog>>()
const stepUpToken = ref('')
const stepUpExpireAt = ref(0)

async function ensureStepUp(): Promise<string> {
  if (stepUpToken.value && Date.now() < stepUpExpireAt.value) return stepUpToken.value
  const r = await stepUpRef.value!.open()
  stepUpToken.value = r.stepUpToken
  stepUpExpireAt.value = Date.now() + (r.expiresIn - 10) * 1000
  return stepUpToken.value
}

const loading = ref(false)
const savingBackup = ref(false)
const savingDemo = ref(false)
const runningBackup = ref(false)
const backups = ref<BackupFile[]>([])

const backup = reactive({ enabled: false, time: '02:00', retention: 7, dir: '' })
const mysqldumpAvailable = ref(false)
const dbBackend = ref('')
const showDemoAccounts = ref(false)

const purgeVisible = ref(false)
const purging = ref(false)
const purgeForm = reactive({ password: '', confirm: '', emailCode: '', forceBackupSkip: false })
/* B14：清空前的邮箱确认码（密码 + 确认词之外的第三道闸门） */
const purgeCodeSending = ref(false)
const purgeCodeCountdown = ref(0)
const purgeCodeDebug = ref('')
let purgeCodeTimer: number | undefined

function startPurgeCountdown(seconds: number) {
  purgeCodeCountdown.value = seconds
  window.clearInterval(purgeCodeTimer)
  purgeCodeTimer = window.setInterval(() => {
    purgeCodeCountdown.value -= 1
    if (purgeCodeCountdown.value <= 0) window.clearInterval(purgeCodeTimer)
  }, 1000)
}

onUnmounted(() => window.clearInterval(purgeCodeTimer))

/* ---------- 记录时间修正 ---------- */
const retimeForm = reactive({ bizType: 'report', key: '' })
const retimeResult = ref<RetimeLookupResult | null>(null)
const retimeField = ref('')
const retimeNewValue = ref('')
const retimeReason = ref('')
const retimeSearching = ref(false)
const retimeSaving = ref(false)

/**
 * 可修正时间的业务类型。
 *
 * `approval_record`（审批时间线）整类已从后端 `_RETIME_TARGETS` 移除 —— 审批记录属 C1 审计
 * 证据，管理员可任意改写就等于证据失去价值；`report` 的 `seal_time` 同样被剔除（它是 C2
 * 电子签名的绑定内容），这里由服务端 `retimeLookup` 下发字段，前端不再枚举。
 */
const retimeBizOptions = computed(() => [
  { value: 'report', label: t('admin.maintenance.retimeBizReport') },
  { value: 'settlement', label: t('admin.maintenance.retimeBizSettlement') },
  { value: 'invoice', label: t('admin.maintenance.retimeBizInvoice') },
  { value: 'payment', label: t('admin.maintenance.retimeBizPayment') },
])

function resetRetimeResult() {
  retimeResult.value = null
  retimeField.value = ''
  retimeNewValue.value = ''
}

async function doRetimeLookup() {
  if (!retimeForm.key.trim()) {
    ElMessage.warning(t('admin.maintenance.retimeKeyRequired'))
    return
  }
  retimeSearching.value = true
  resetRetimeResult()
  try {
    const data = await retimeLookup(retimeForm.bizType, retimeForm.key.trim())
    retimeResult.value = data
    retimeField.value = data.fields[0]?.field ?? ''
  } catch {
    /* http notifies */
  } finally {
    retimeSearching.value = false
  }
}

async function doRetimeSave() {
  if (!retimeResult.value || !retimeField.value) {
    ElMessage.warning(t('admin.maintenance.retimePickFirst'))
    return
  }
  if (!retimeNewValue.value) {
    ElMessage.warning(t('admin.maintenance.retimeNewRequired'))
    return
  }
  if (!retimeReason.value.trim()) {
    ElMessage.warning(t('admin.maintenance.retimeReasonRequired'))
    return
  }
  retimeSaving.value = true
  try {
    await retimeRecord({
      bizType: retimeForm.bizType,
      id: retimeResult.value.id,
      field: retimeField.value,
      value: retimeNewValue.value,
      reason: retimeReason.value.trim(),
    })
    ElMessage.success(t('common.message.saveSuccess'))
    retimeReason.value = ''
    await doRetimeLookup()
  } catch {
    /* http notifies */
  } finally {
    retimeSaving.value = false
  }
}

async function load() {
  loading.value = true
  try {
    const data = await getMaintenanceSettings()
    Object.assign(backup, {
      enabled: data.backup.enabled,
      time: data.backup.time,
      retention: data.backup.retention,
      dir: data.backup.dir,
    })
    mysqldumpAvailable.value = data.backup.mysqldumpAvailable
    dbBackend.value = data.backup.dbBackend
    showDemoAccounts.value = data.showDemoAccounts
    backups.value = await listBackups()
  } catch {
    /* http notifies */
  } finally {
    loading.value = false
  }
}

onMounted(() => void load())

async function refreshBackups() {
  try {
    backups.value = await listBackups()
  } catch {
    /* http notifies */
  }
}

async function saveBackupSettings() {
  if (!/^([01]\d|2[0-3]):[0-5]\d$/.test(backup.time)) {
    ElMessage.warning(t('admin.maintenance.timeInvalid'))
    return
  }
  savingBackup.value = true
  try {
    const data = await updateMaintenanceSettings({
      backup: {
        enabled: backup.enabled,
        time: backup.time,
        retention: backup.retention,
        dir: backup.dir,
      },
    })
    Object.assign(backup, {
      enabled: data.backup.enabled,
      time: data.backup.time,
      retention: data.backup.retention,
      dir: data.backup.dir,
    })
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http notifies */
  } finally {
    savingBackup.value = false
  }
}

async function saveDemoSetting() {
  savingDemo.value = true
  try {
    const data = await updateMaintenanceSettings({ showDemoAccounts: showDemoAccounts.value })
    showDemoAccounts.value = data.showDemoAccounts
    branding.apply({ showDemoAccounts: data.showDemoAccounts })
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http notifies */
  } finally {
    savingDemo.value = false
  }
}

async function doRunBackup() {
  runningBackup.value = true
  try {
    const info = await runBackup()
    ElMessage.success(t('admin.maintenance.runDone', { name: info.name }))
    await refreshBackups()
  } catch {
    /* http notifies */
  } finally {
    runningBackup.value = false
  }
}

async function doDeleteBackup(row: BackupFile) {
  try {
    await ElMessageBox.confirm(t('admin.maintenance.deleteConfirm', { name: row.name }), t('common.action.confirm'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await deleteBackup(row.name)
    ElMessage.success(t('common.message.deleteSuccess'))
    await refreshBackups()
  } catch {
    /* http notifies */
  }
}

function formatSize(size: number): string {
  if (size >= 1024 * 1024) return `${(size / 1024 / 1024).toFixed(1)} MB`
  if (size >= 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${size} B`
}

function backupActions(row: BackupFile): ActionItem[] {
  // 下载需要 admin:backup:manage（后端已收紧），且必须过 step-up 二次验证
  const actions: ActionItem[] = [{ key: 'download', tip: 'common.action.download', perm: 'admin:backup:manage' }]
  if (row.filesName) {
    actions.push({ key: 'downloadFiles', tip: 'admin.maintenance.downloadFiles', perm: 'admin:backup:manage' })
  }
  // 校验不需要 step-up（只读重算哈希），但仍是 admin:backup:manage
  actions.push({ key: 'verify', tip: 'admin.maintenance.verify', perm: 'admin:backup:manage' })
  actions.push({
    key: 'delete',
    tip: 'common.action.delete',
    perm: 'admin:backup:manage',
    dangerRequest: () => ({
      title: row.name,
      remove: () => deleteBackup(row.name),
      onDone: () => {
        void refreshBackups()
      },
    }),
  })
  return actions
}

/* ---------- 备份校验（sha256 + 行数基线） ---------- */
const verifyVisible = ref(false)
const verifying = ref(false)
const verifyName = ref('')
const verifyResult = ref<BackupVerifyResult | null>(null)

async function doVerifyBackup(row: BackupFile) {
  verifyName.value = row.name
  verifyResult.value = null
  verifyVisible.value = true
  verifying.value = true
  try {
    verifyResult.value = await verifyBackup(row.name)
  } catch {
    verifyVisible.value = false
  } finally {
    verifying.value = false
  }
}

async function onBackupAction(key: string, row: BackupFile) {
  if (key === 'delete') {
    await doDeleteBackup(row)
    return
  }
  if (key === 'verify') {
    await doVerifyBackup(row)
    return
  }
  if (key !== 'download' && key !== 'downloadFiles') return
  let token: string
  try {
    token = await ensureStepUp()
  } catch {
    return // 用户取消二次验证
  }
  try {
    if (key === 'download') await downloadBackup(row.name, token)
    else await downloadBackupFiles(row.name, token)
  } catch {
    /* http 层已提示 */
  }
}

function openPurge() {
  purgeForm.password = ''
  purgeForm.confirm = ''
  purgeForm.emailCode = ''
  purgeForm.forceBackupSkip = false
  purgeCodeDebug.value = ''
  purgeCodeCountdown.value = 0
  window.clearInterval(purgeCodeTimer)
  purgeVisible.value = true
}

async function sendPurgeEmailCode() {
  purgeCodeSending.value = true
  try {
    const r = await sendPurgeCode()
    purgeCodeDebug.value = r.debugCode ?? ''
    startPurgeCountdown(r.cooldown || 60)
    ElMessage.success(t('admin.maintenance.purgeCodeSent', { target: r.target }))
  } catch {
    /* http notifies */
  } finally {
    purgeCodeSending.value = false
  }
}

async function doPurge() {
  if (!purgeForm.password) {
    ElMessage.warning(t('admin.maintenance.purgePasswordRequired'))
    return
  }
  if (purgeForm.confirm !== 'CLEAR') {
    ElMessage.warning(t('admin.maintenance.purgeConfirmMismatch'))
    return
  }
  if (!/^\d{6}$/.test(purgeForm.emailCode)) {
    ElMessage.warning(t('admin.maintenance.purgeCodeRequired'))
    return
  }
  purging.value = true
  try {
    await purgeData({
      password: purgeForm.password,
      confirm: purgeForm.confirm,
      emailCode: purgeForm.emailCode,
      forceBackupSkip: purgeForm.forceBackupSkip,
    })
    purgeVisible.value = false
    ElMessage.success(t('admin.maintenance.purgeDone'))
    // 会话已被服务端吊销，直接清本地状态回登录页
    await auth.doLogout()
    router.replace('/login')
  } catch {
    /* http notifies */
  } finally {
    purging.value = false
  }
}
</script>

<template>
  <div v-loading="loading" class="bs-page bs-page--scroll">
    <PageHeader :title="t('admin.maintenance.title')" />

    <div class="maintenance-grid">
      <el-card class="maintenance-card" shadow="never">
        <template #header>
          <span class="card-title">{{ t('admin.maintenance.backupSettings') }}</span>
        </template>
        <el-form label-width="140px" class="maintenance-form">
          <el-form-item :label="t('admin.maintenance.enabled')">
            <el-switch v-model="backup.enabled" v-permission="'admin:backup:manage'" />
            <span class="form-tip inline-tip">{{ t('admin.maintenance.enabledTip') }}</span>
          </el-form-item>
          <el-form-item :label="t('admin.maintenance.time')">
            <el-input v-model="backup.time" placeholder="02:00" class="time-input" maxlength="5" />
          </el-form-item>
          <el-form-item :label="t('admin.maintenance.retention')">
            <el-input-number v-model="backup.retention" :min="1" :max="90" />
            <span class="form-tip inline-tip">{{ t('admin.maintenance.retentionTip') }}</span>
          </el-form-item>
          <el-form-item :label="t('admin.maintenance.dir')">
            <el-input v-model="backup.dir" :placeholder="t('admin.maintenance.dirPlaceholder')" class="form-input" />
          </el-form-item>
          <el-form-item :label="t('admin.maintenance.tool')">
            <el-tag v-if="dbBackend === 'sqlite'" type="info">{{ t('admin.maintenance.toolSqlite') }}</el-tag>
            <el-tag v-else-if="mysqldumpAvailable" type="success">{{ t('admin.maintenance.toolMysqldump') }}</el-tag>
            <el-tag v-else type="warning">{{ t('admin.maintenance.toolBuiltin') }}</el-tag>
            <span v-if="dbBackend !== 'sqlite' && !mysqldumpAvailable" class="form-tip inline-tip">
              {{ t('admin.maintenance.toolUnavailable') }}
            </span>
          </el-form-item>
          <el-form-item>
            <el-button
              v-permission="'admin:backup:manage'"
              type="primary"
              :loading="savingBackup"
              @click="saveBackupSettings"
            >
              {{ t('common.action.save') }}
            </el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <el-card class="maintenance-card" shadow="never">
        <template #header>
          <div class="card-header-row">
            <span class="card-title">{{ t('admin.maintenance.list') }}</span>
            <el-button
              v-permission="'admin:backup:manage'"
              type="primary"
              plain
              :loading="runningBackup"
              @click="doRunBackup"
            >
              {{ t('admin.maintenance.runNow') }}
            </el-button>
          </div>
        </template>
        <el-table :data="backups" size="small" class="backup-table">
          <el-table-column prop="name" :label="t('admin.maintenance.fileName')" min-width="240" sortable show-overflow-tooltip />
          <el-table-column prop="size" :label="t('admin.maintenance.size')" width="90" sortable align="right">
            <template #default="{ row }">{{ formatSize(row.size) }}</template>
          </el-table-column>
          <el-table-column prop="createdAt" :label="t('admin.maintenance.createdAt')" width="160" sortable />
          <el-table-column prop="kind" :label="t('admin.maintenance.kind')" width="90" sortable>
            <template #default="{ row }">
              {{ row.kind === 'auto' ? t('admin.maintenance.kindAuto') : t('admin.maintenance.kindManual') }}
            </template>
          </el-table-column>
          <el-table-column :label="t('common.action.operate')" width="130" fixed="right" align="center" header-align="center">
            <template #default="{ row }">
              <ActionBar :actions="backupActions(row as BackupFile)" @select="(key: string) => void onBackupAction(key, row as BackupFile)" />
            </template>
          </el-table-column>
          <template #empty>{{ t('admin.maintenance.empty') }}</template>
        </el-table>
      </el-card>

      <el-card class="maintenance-card" shadow="never">
        <template #header>
          <span class="card-title">{{ t('admin.maintenance.debug') }}</span>
        </template>
        <el-form label-width="140px" class="maintenance-form">
          <el-form-item :label="t('admin.maintenance.showDemoAccounts')">
            <el-switch v-model="showDemoAccounts" v-permission="'admin:backup:manage'" />
            <span class="form-tip inline-tip">{{ t('admin.maintenance.showDemoTip') }}</span>
          </el-form-item>
          <el-form-item>
            <el-button
              v-permission="'admin:backup:manage'"
              type="primary"
              :loading="savingDemo"
              @click="saveDemoSetting"
            >
              {{ t('common.action.save') }}
            </el-button>
          </el-form-item>
        </el-form>
      </el-card>

      <el-card v-permission="'admin:maintenance:retime'" class="maintenance-card" shadow="never">
        <template #header>
          <span class="card-title">{{ t('admin.maintenance.retimeTitle') }}</span>
        </template>
        <p class="retime-tip">{{ t('admin.maintenance.retimeTip') }}</p>
        <el-form label-width="140px" class="maintenance-form">
          <el-form-item :label="t('admin.maintenance.retimeBizType')">
            <el-select v-model="retimeForm.bizType" class="retime-biz-select" @change="resetRetimeResult">
              <el-option v-for="o in retimeBizOptions" :key="o.value" :value="o.value" :label="o.label" />
            </el-select>
          </el-form-item>
          <el-form-item :label="t('admin.maintenance.retimeKey')">
            <el-input
              v-model="retimeForm.key"
              class="form-input"
              :placeholder="t('admin.maintenance.retimeKeyPlaceholder')"
              @keyup.enter="doRetimeLookup"
            />
            <el-button class="retime-search-btn" :loading="retimeSearching" @click="doRetimeLookup">
              {{ t('common.action.search') }}
            </el-button>
          </el-form-item>
          <template v-if="retimeResult">
            <el-form-item :label="t('admin.maintenance.retimeField')">
              <el-radio-group v-model="retimeField">
                <el-radio v-for="f in retimeResult.fields" :key="f.field" :value="f.field">
                  {{ f.fieldLabel }}{{ t('common.format.parenOpen') }}{{ f.value || '-' }}{{ t('common.format.parenClose') }}
                </el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item :label="t('admin.maintenance.retimeNewValue')">
              <el-date-picker
                v-model="retimeNewValue"
                type="datetime"
                value-format="YYYY-MM-DD HH:mm:ss"
                :placeholder="t('admin.maintenance.retimeNewPlaceholder')"
              />
            </el-form-item>
            <el-form-item :label="t('admin.maintenance.retimeReason')" required>
              <el-input v-model="retimeReason" class="form-input" maxlength="255" />
            </el-form-item>
            <el-form-item>
              <el-button type="primary" :loading="retimeSaving" @click="doRetimeSave">
                {{ t('common.action.save') }}
              </el-button>
            </el-form-item>
          </template>
        </el-form>
      </el-card>

      <el-card class="maintenance-card danger-card" shadow="never">
        <template #header>
          <span class="card-title danger-title">{{ t('admin.maintenance.danger') }}</span>
        </template>
        <p class="danger-desc">{{ t('admin.maintenance.dangerDesc') }}</p>
        <el-button v-permission="'admin:maintenance:purge'" type="danger" @click="openPurge">
          {{ t('admin.maintenance.purgeBtn') }}
        </el-button>
      </el-card>
    </div>

    <el-dialog v-model="purgeVisible" :title="t('admin.maintenance.purgeDialogTitle')" width="var(--bs-layout-dialog-sm)">
      <el-alert type="error" :closable="false" class="purge-alert">
        <p>{{ t('admin.maintenance.purgeWarn1') }}</p>
        <p>{{ t('admin.maintenance.purgeWarn2') }}</p>
        <p>{{ t('admin.maintenance.purgeWarn3') }}</p>
        <p>{{ t('admin.maintenance.purgeWarn4') }}</p>
      </el-alert>
      <el-form label-width="110px" class="purge-form">
        <el-form-item :label="t('admin.maintenance.purgePassword')" required>
          <el-input v-model="purgeForm.password" type="password" show-password />
        </el-form-item>
        <el-form-item :label="t('admin.maintenance.purgeConfirm')" required>
          <el-input v-model="purgeForm.confirm" placeholder="CLEAR" />
          <div class="form-tip">{{ t('admin.maintenance.purgeConfirmTip') }}</div>
        </el-form-item>
        <el-form-item :label="t('admin.maintenance.purgeEmailCode')" required>
          <div class="purge-code-row">
            <el-input
              v-model="purgeForm.emailCode"
              maxlength="6"
              inputmode="numeric"
              :placeholder="t('admin.maintenance.purgeEmailCodePlaceholder')"
            />
            <el-button
              :loading="purgeCodeSending"
              :disabled="purgeCodeCountdown > 0"
              @click="sendPurgeEmailCode"
            >
              {{
                purgeCodeCountdown > 0
                  ? t('admin.maintenance.purgeCodeResendAfter', { s: purgeCodeCountdown })
                  : t('admin.maintenance.purgeSendCode')
              }}
            </el-button>
          </div>
          <div class="form-tip">{{ t('admin.maintenance.purgeEmailCodeTip') }}</div>
        </el-form-item>
        <el-alert
          v-if="purgeCodeDebug"
          type="warning"
          :closable="false"
          class="purge-debug"
          :title="t('admin.maintenance.purgeCodeDebugTip', { code: purgeCodeDebug })"
        />
        <el-form-item>
          <el-checkbox v-model="purgeForm.forceBackupSkip">{{ t('admin.maintenance.forceBackupSkip') }}</el-checkbox>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="purgeVisible = false">{{ t('common.action.cancel') }}</el-button>
        <el-button type="danger" :loading="purging" @click="doPurge">
          {{ t('admin.maintenance.purgeConfirmBtn') }}
        </el-button>
      </template>
    </el-dialog>

    <!-- 备份校验结果（sha256 重算 vs .meta.json 基线） -->
    <el-dialog
      v-model="verifyVisible"
      :title="t('admin.maintenance.verifyTitle')"
      width="var(--bs-layout-dialog-lg)"
    >
      <div v-loading="verifying">
        <p class="verify-name">{{ verifyName }}</p>
        <template v-if="verifyResult">
          <el-alert
            :type="verifyResult.ok ? 'success' : 'error'"
            :closable="false"
            show-icon
            :title="verifyResult.ok ? t('admin.maintenance.verifyOk') : t('admin.maintenance.verifyFailed')"
          />
          <p v-if="verifyResult.error" class="verify-error">{{ verifyResult.error }}</p>
          <el-table v-if="verifyResult.checks?.length" :data="verifyResult.checks" size="small" class="verify-table">
            <el-table-column prop="target" :label="t('admin.maintenance.verifyTarget')" min-width="200" />
            <el-table-column :label="t('admin.maintenance.verifyExpected')" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.expected || '-' }}</template>
            </el-table-column>
            <el-table-column :label="t('admin.maintenance.verifyActual')" min-width="220" show-overflow-tooltip>
              <template #default="{ row }">{{ row.actual || '-' }}</template>
            </el-table-column>
            <el-table-column :label="t('admin.maintenance.verifyResult')" width="90" align="center">
              <template #default="{ row }">
                <el-tag :type="row.ok ? 'success' : 'danger'" size="small" effect="light" round>
                  {{ row.ok ? t('common.action.yes') : t('common.action.no') }}
                </el-tag>
              </template>
            </el-table-column>
          </el-table>
          <p v-if="verifyResult.totalRows != null" class="verify-rows">
            {{ t('admin.maintenance.verifyTotalRows') }}: {{ verifyResult.totalRows }}
          </p>
        </template>
      </div>
      <template #footer>
        <el-button @click="verifyVisible = false">{{ t('common.action.close') }}</el-button>
      </template>
    </el-dialog>

    <!-- 备份下载的 step-up 二次验证（后端强制要求 X-Step-Up-Token） -->
    <StepUpDialog ref="stepUpRef" />
  </div>
</template>

<style scoped>
.maintenance-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(min(480px, 100%), 1fr));
  gap: var(--bs-layout-section-gap);
  align-items: start;
}

.maintenance-card {
  min-width: 0;
}

.card-title {
  font-weight: 600;
}

.card-header-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.maintenance-form {
  max-width: var(--bs-layout-form-max-width);
}

.form-input {
  max-width: var(--bs-layout-field-max-width);
}

.time-input {
  max-width: 120px;
}

.form-tip {
  width: 100%;
  margin-top: 4px;
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.inline-tip {
  width: auto;
  margin-top: 0;
  margin-left: var(--bs-space-2);
}

.purge-code-row {
  display: flex;
  gap: var(--bs-space-2);
  width: 100%;
}

.purge-debug {
  margin-bottom: var(--bs-space-3);
}

.backup-table {
  width: 100%;
}

.danger-card {
  border-color: var(--bs-color-danger-border, var(--el-color-danger-light-5));
}

.danger-title {
  color: var(--el-color-danger);
}

.danger-desc {
  margin: 0 0 var(--bs-space-3);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.8;
  white-space: pre-line;
}

.purge-alert {
  margin-bottom: var(--bs-space-4);
}

.purge-alert p {
  margin: 0;
  line-height: 1.8;
}

.purge-form {
  margin-top: var(--bs-space-2);
}

.retime-tip {
  margin: 0 0 var(--bs-space-3);
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
  line-height: 1.8;
}

.retime-biz-select {
  max-width: 240px;
}

.retime-search-btn {
  margin-left: var(--bs-space-2);
}

.verify-name {
  margin: 0 0 var(--bs-space-2);
  font-family: var(--bs-typography-font-family-mono, monospace);
  word-break: break-all;
}

.verify-error {
  margin: var(--bs-space-2) 0 0;
  color: var(--bs-color-semantic-danger);
}

.verify-table {
  margin-top: var(--bs-space-3);
}

.verify-rows {
  margin: var(--bs-space-2) 0 0;
  color: var(--bs-color-fg-secondary);
  font-size: var(--bs-typography-font-size-sm);
}
</style>
