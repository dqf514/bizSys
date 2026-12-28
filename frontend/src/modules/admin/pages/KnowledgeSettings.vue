<script setup lang="ts">
/**
 * 文件管理 → 文件设置（企业级策略中心）：
 * - 上传与存储（格式/大小、存储后端模式、NAS 挂载目录路径与写测试）
 * - 权限与共享（共享空间默认可见、外部分享开关、自助授权开关、外链默认值）
 * - 配额管理（个人空间配额）
 * - 审计策略（下载/预览写审计开关）
 *
 * 所有开关在后端业务逻辑真实生效；路由沿用 KnowledgeSettings（菜单 name 不变，角色授权不变）。
 */
import { onMounted, reactive, ref } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import PageHeader from '@/components/common/PageHeader.vue'
import { getKnowledgeSettings, testFileHubStorage, updateKnowledgeSettings } from '@/api/knowledge'

defineOptions({ name: 'KnowledgeSettings' })

const { t } = useI18n()

const loading = ref(false)
const saving = ref(false)
const testing = ref(false)
const activeTab = ref('storage')
const defaultExt = ref<string[]>([])
const effectiveRoot = ref('')

interface TestResult {
  ok: boolean
  path: string
  writable: boolean
  totalGb: number
  freeGb: number
  latencyMs: number
  message: string
}
const testResult = ref<TestResult | null>(null)

const form = reactive({
  allowedExt: [] as string[],
  maxMb: 100,
  previewMaxChars: 20000,
  storageBackend: 'local' as 'local' | 'nas',
  storageRoot: '',
  sharedDefaultRead: true,
  allowExternalLink: true,
  allowSelfAcl: true,
  linkDefaultExpireDays: 7,
  linkDefaultPerm: 'read',
  quotaEnabled: false,
  personalQuotaMb: 10240,
  auditDownload: true,
  auditPreview: false,
})

async function load() {
  loading.value = true
  try {
    const data = await getKnowledgeSettings()
    form.allowedExt = data.allowedExt ?? []
    form.maxMb = data.maxMb
    form.previewMaxChars = data.previewMaxChars
    form.storageBackend = data.storageBackend ?? 'local'
    form.storageRoot = data.storageRoot ?? ''
    form.sharedDefaultRead = data.sharedDefaultRead ?? true
    form.allowExternalLink = data.allowExternalLink ?? true
    form.allowSelfAcl = data.allowSelfAcl ?? true
    form.linkDefaultExpireDays = data.linkDefaultExpireDays ?? 7
    form.linkDefaultPerm = data.linkDefaultPerm ?? 'read'
    form.quotaEnabled = data.quotaEnabled ?? false
    form.personalQuotaMb = data.personalQuotaMb ?? 10240
    form.auditDownload = data.auditDownload ?? true
    form.auditPreview = data.auditPreview ?? false
    defaultExt.value = data.defaultAllowedExt ?? []
    effectiveRoot.value = data.effectiveStorageRoot ?? ''
  } catch {
    /* http 层已提示 */
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    await updateKnowledgeSettings({ ...form, allowedExt: [...form.allowedExt] })
    ElMessage.success(t('knowledge.settings.saved'))
    await load()
  } catch {
    /* http 层已提示 */
  } finally {
    saving.value = false
  }
}

async function runStorageTest() {
  testing.value = true
  try {
    testResult.value = await testFileHubStorage(form.storageRoot)
  } catch {
    /* http 已提示 */
  } finally {
    testing.value = false
  }
}

onMounted(() => void load())
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <PageHeader :title="t('knowledge.settings.title')">
      <template #actions>
        <el-button v-permission="'knowledge:setting:edit'" type="primary" :loading="saving" @click="save">
          {{ t('common.action.save') }}
        </el-button>
      </template>
    </PageHeader>

    <div class="bs-page-card" v-loading="loading">
      <el-tabs v-model="activeTab">
        <!-- 1. 上传与存储 -->
        <el-tab-pane :label="t('knowledge.settings.tabStorage')" name="storage">
          <el-form label-position="top" class="settings-form">
            <el-form-item :label="t('knowledge.settings.storageBackend')">
              <el-radio-group v-model="form.storageBackend">
                <el-radio value="local">{{ t('knowledge.settings.storageLocal') }}</el-radio>
                <el-radio value="nas">{{ t('knowledge.settings.storageNas') }}</el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.storageRoot')">
              <el-input v-model="form.storageRoot" maxlength="255" clearable placeholder="/mnt/bizsys-nas" />
              <div class="settings-tip">{{ t('knowledge.settings.storageRootTip') }}</div>
              <div class="settings-tip">
                {{ t('knowledge.settings.effectiveRoot') }}{{ t('common.format.colon') }}{{ effectiveRoot }}
              </div>
              <el-button :loading="testing" style="margin-top: var(--bs-space-2)" @click="runStorageTest">
                {{ t('knowledge.settings.testStorage') }}
              </el-button>
              <el-alert
                v-if="testResult"
                :type="testResult.ok ? 'success' : 'error'"
                :closable="false"
                style="margin-top: var(--bs-space-2); width: 100%"
              >
                <template #title>
                  <span v-if="testResult.ok">
                    {{ t('knowledge.settings.testOk') }} · {{ testResult.path }}
                    <template v-if="testResult.totalGb">
                      · {{ t('knowledge.settings.freeSpace') }} {{ testResult.freeGb }} / {{ t('knowledge.settings.totalSpace') }} {{ testResult.totalGb }} {{ t('knowledge.settings.gbUnit') }}
                    </template>
                  </span>
                  <span v-else>{{ testResult.message }}</span>
                </template>
              </el-alert>
            </el-form-item>
            <el-divider />
            <el-form-item :label="t('knowledge.settings.allowedExt')">
              <el-select
                v-model="form.allowedExt"
                multiple
                filterable
                allow-create
                default-first-option
                :placeholder="t('knowledge.settings.allowedExtTip')"
                style="width: 100%"
              >
                <el-option v-for="ext in defaultExt" :key="ext" :label="ext" :value="ext" />
              </el-select>
              <div class="settings-tip">{{ t('knowledge.settings.allowedExtTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.maxMb')">
              <el-input-number v-model="form.maxMb" :min="1" :max="2048" />
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.previewMaxChars')">
              <el-input-number v-model="form.previewMaxChars" :min="1000" :max="200000" :step="1000" />
            </el-form-item>
            <div class="settings-tip">
              {{ t('knowledge.settings.defaultExt') }}{{ t('common.format.colon') }}{{ defaultExt.join(', ') }}
            </div>
          </el-form>
        </el-tab-pane>

        <!-- 2. 权限与共享 -->
        <el-tab-pane :label="t('knowledge.settings.tabPolicy')" name="policy">
          <el-form label-position="top" class="settings-form">
            <el-form-item :label="t('knowledge.settings.sharedDefaultRead')">
              <el-switch v-model="form.sharedDefaultRead" />
              <div class="settings-tip">{{ t('knowledge.settings.sharedDefaultReadTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.allowExternalLink')">
              <el-switch v-model="form.allowExternalLink" />
              <div class="settings-tip">{{ t('knowledge.settings.allowExternalLinkTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.allowSelfAcl')">
              <el-switch v-model="form.allowSelfAcl" />
              <div class="settings-tip">{{ t('knowledge.settings.allowSelfAclTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.linkDefaultExpireDays')">
              <el-input-number v-model="form.linkDefaultExpireDays" :min="0" :max="3650" />
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.linkDefaultPerm')">
              <el-select v-model="form.linkDefaultPerm" style="width: 260px">
                <el-option :label="t('knowledge.link.permRead')" value="read" />
                <el-option :label="t('knowledge.link.permUpload')" value="upload" />
                <el-option :label="t('knowledge.link.permEdit')" value="edit" />
              </el-select>
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 3. 配额管理 -->
        <el-tab-pane :label="t('knowledge.settings.tabQuota')" name="quota">
          <el-form label-position="top" class="settings-form">
            <el-form-item :label="t('knowledge.settings.quotaEnabled')">
              <el-switch v-model="form.quotaEnabled" />
              <div class="settings-tip">{{ t('knowledge.settings.quotaEnabledTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.personalQuotaMb')">
              <el-input-number v-model="form.personalQuotaMb" :min="1" :max="1048576" :step="1024" :disabled="!form.quotaEnabled" />
            </el-form-item>
          </el-form>
        </el-tab-pane>

        <!-- 4. 审计策略 -->
        <el-tab-pane :label="t('knowledge.settings.tabAudit')" name="audit">
          <el-form label-position="top" class="settings-form">
            <el-form-item :label="t('knowledge.settings.auditDownload')">
              <el-switch v-model="form.auditDownload" />
              <div class="settings-tip">{{ t('knowledge.settings.auditDownloadTip') }}</div>
            </el-form-item>
            <el-form-item :label="t('knowledge.settings.auditPreview')">
              <el-switch v-model="form.auditPreview" />
              <div class="settings-tip">{{ t('knowledge.settings.auditPreviewTip') }}</div>
            </el-form-item>
          </el-form>
        </el-tab-pane>
      </el-tabs>
    </div>
  </div>
</template>

<style scoped>
.settings-form {
  max-width: var(--bs-layout-form-max-width);
}

.settings-tip {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
  line-height: 1.5;
}
</style>
