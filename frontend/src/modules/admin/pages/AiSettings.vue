<script setup lang="ts">
import { onMounted, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import {
  getAiCenterSettings,
  getAiConnection,
  listAiPrompts,
  updateAiCenterSettings,
  updateAiConnection,
} from '@/api/ai'
import type { AiFeatureKey, AiMaskingLevel, AiModelPrice, AiPromptInfo } from '@/api/types'
import PageHeader from '@/components/common/PageHeader.vue'
import { useAiCapabilities } from '@/composables/useAiCapabilities'

defineOptions({ name: 'AiSettings' })

const { t } = useI18n()
const aiCaps = useAiCapabilities()

const FEATURES: AiFeatureKey[] = [
  'quote',
  'contract_ocr',
  'task_photo',
  'report_summary',
  'approval_assist',
  'contract_risk',
  'report_assist',
  'nl_query',
  'hr_prefill',
  'oa_prefill',
  'flow_route',
  'flow_anomaly',
  'tender_assist',
  'sample_ocr',
  'invoice_ocr',
  'price_ref',
  'assistant',
  'daily_digest',
  'knowledge',
]

const MASKING_LEVELS: AiMaskingLevel[] = ['off', 'standard', 'strict']

const loading = ref(false)
const saving = ref(false)
const globalEnabled = ref(false)
const features = reactive<Record<AiFeatureKey, boolean>>({
  quote: true,
  contract_ocr: true,
  task_photo: true,
  report_summary: true,
  approval_assist: true,
  contract_risk: true,
  report_assist: true,
  nl_query: true,
  hr_prefill: true,
  oa_prefill: true,
  flow_route: true,
  flow_anomaly: true,
  tender_assist: true,
  sample_ocr: true,
  invoice_ocr: true,
  price_ref: true,
  assistant: true,
  daily_digest: true,
  knowledge: true,
})
const quota = reactive({
  userDailyCalls: 0,
  userDailyTokens: 0,
  globalDailyTokens: 0,
})
const masking = ref<AiMaskingLevel>('standard')
const modelPrices = ref<AiModelPrice[]>([])
const prompts = ref<AiPromptInfo[]>([])

/* ---------------- 模型连接（0.22.0 从「系统设置」并入） ---------------- */

const savingConn = ref(false)
const conn = reactive({
  enabled: false,
  baseUrl: '',
  apiKey: '',
  apiKeySet: false,
  model: '',
  visionModel: '',
  timeout: 30,
  baseUrlAllowlist: '',
})

async function loadConnection() {
  try {
    const data = await getAiConnection()
    conn.enabled = data.enabled
    conn.baseUrl = data.baseUrl ?? ''
    conn.apiKey = ''
    conn.apiKeySet = Boolean(data.apiKeySet)
    conn.model = data.model ?? ''
    conn.visionModel = data.visionModel ?? ''
    conn.timeout = data.timeout || 30
    conn.baseUrlAllowlist = (data.baseUrlAllowlist ?? []).join(', ')
  } catch {
    /* http layer already notified */
  }
}

async function saveConnection() {
  savingConn.value = true
  try {
    const payload = {
      enabled: conn.enabled,
      baseUrl: conn.baseUrl.trim(),
      model: conn.model.trim(),
      visionModel: conn.visionModel.trim(),
      timeout: conn.timeout || 30,
      baseUrlAllowlist: conn.baseUrlAllowlist
        // 兼容中文逗号（U+FF0C）—— 字面量里不能直接写中文字符，scan:literal:strict 会拦
        .split(/[,\uFF0C\s]+/)
        .map((s) => s.trim())
        .filter(Boolean),
    }
    // API Key 留空 = 不修改（后端按空串跳过写入）
    const data = await updateAiConnection(
      conn.apiKey.trim() ? { ...payload, apiKey: conn.apiKey.trim() } : payload,
    )
    conn.apiKey = ''
    conn.apiKeySet = Boolean(data.apiKeySet)
    await aiCaps.refresh()
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http layer already notified */
  } finally {
    savingConn.value = false
  }
}

function addPriceRow() {
  modelPrices.value.push({ model: '', input: 0, output: 0 })
}

function removePriceRow(idx: number) {
  modelPrices.value.splice(idx, 1)
}

async function load() {
  loading.value = true
  try {
    const data = await getAiCenterSettings()
    globalEnabled.value = data.enabled
    for (const f of FEATURES) features[f] = data.features[f] ?? true
    quota.userDailyCalls = data.quota.userDailyCalls
    quota.userDailyTokens = data.quota.userDailyTokens
    quota.globalDailyTokens = data.quota.globalDailyTokens
    masking.value = data.masking
    modelPrices.value = data.modelPrices.map((p) => ({ ...p }))
    prompts.value = await listAiPrompts()
    await loadConnection()
  } catch {
    /* http layer already notified */
  } finally {
    loading.value = false
  }
}

async function save() {
  saving.value = true
  try {
    await updateAiCenterSettings({
      features: { ...features },
      quota: { ...quota },
      masking: masking.value,
      modelPrices: modelPrices.value.filter((p) => p.model.trim()),
    })
    await aiCaps.refresh()
    ElMessage.success(t('common.message.saveSuccess'))
  } catch {
    /* http layer already notified */
  } finally {
    saving.value = false
  }
}

onMounted(load)
</script>

<template>
  <div class="bs-page bs-page--scroll" v-loading="loading">
    <PageHeader :title="t('ai.settings.title')" />

    <el-alert
      v-if="!globalEnabled"
      type="warning"
      :closable="false"
      :title="t('ai.settings.connectionTip')"
      class="connection-alert"
    />

    <!-- 模型连接：0.22.0 起从「系统设置」并入 AI 中心 -->
    <el-card shadow="never" class="settings-card">
      <template #header>
        <span class="card-title">{{ t('settings.ai.connection') }}</span>
      </template>
      <div class="field-tip">{{ t('settings.ai.tip') }}</div>
      <el-form label-position="top">
        <div class="field-grid">
          <el-form-item :label="t('settings.ai.enabled')">
            <el-switch v-model="conn.enabled" />
          </el-form-item>
          <el-form-item :label="t('settings.ai.timeout')">
            <el-input-number v-model="conn.timeout" :min="1" :max="300" />
          </el-form-item>
          <el-form-item :label="t('settings.ai.baseUrl')" class="field-span-all">
            <el-input
              v-model="conn.baseUrl"
              :placeholder="t('settings.ai.baseUrlPlaceholder')"
              maxlength="255"
            />
          </el-form-item>
          <el-form-item :label="t('settings.ai.apiKey')">
            <el-input
              v-model="conn.apiKey"
              type="password"
              show-password
              maxlength="255"
              :placeholder="
                conn.apiKeySet ? t('settings.ai.apiKeySetPlaceholder') : t('settings.ai.apiKeyPlaceholder')
              "
            />
          </el-form-item>
          <el-form-item :label="t('settings.ai.model')">
            <el-input
              v-model="conn.model"
              :placeholder="t('settings.ai.modelPlaceholder')"
              maxlength="64"
            />
          </el-form-item>
          <el-form-item :label="t('settings.ai.visionModel')">
            <el-input
              v-model="conn.visionModel"
              :placeholder="t('settings.ai.visionModelPlaceholder')"
              maxlength="64"
            />
          </el-form-item>
          <el-form-item :label="t('settings.ai.baseUrlAllowlist')" class="field-span-all">
            <el-input v-model="conn.baseUrlAllowlist" />
            <div class="field-tip field-tip--tight">{{ t('settings.ai.baseUrlAllowlistTip') }}</div>
          </el-form-item>
        </div>
      </el-form>
      <div class="card-actions">
        <el-button type="primary" :loading="savingConn" @click="saveConnection">
          {{ t('settings.ai.save') }}
        </el-button>
      </div>
    </el-card>

    <el-card shadow="never" class="settings-card">
      <template #header>
        <span class="card-title">{{ t('ai.settings.featureSwitches') }}</span>
      </template>
      <div class="feature-grid">
        <div v-for="f in FEATURES" :key="f" class="feature-item">
          <span class="feature-name">{{ t(`ai.feature.${f}`) }}</span>
          <el-switch v-model="features[f]" />
        </div>
      </div>
    </el-card>

    <div class="settings-grid">
      <el-card shadow="never" class="settings-card">
        <template #header>
          <span class="card-title">{{ t('ai.settings.quota') }}</span>
        </template>
        <el-form label-position="top">
          <el-form-item :label="t('ai.settings.userDailyCalls')">
            <el-input-number v-model="quota.userDailyCalls" :min="0" :max="100000" />
          </el-form-item>
          <el-form-item :label="t('ai.settings.userDailyTokens')">
            <el-input-number v-model="quota.userDailyTokens" :min="0" :max="100000000" :step="10000" />
          </el-form-item>
          <el-form-item :label="t('ai.settings.globalDailyTokens')">
            <el-input-number v-model="quota.globalDailyTokens" :min="0" :max="100000000" :step="100000" />
          </el-form-item>
        </el-form>
      </el-card>

      <el-card shadow="never" class="settings-card">
        <template #header>
          <span class="card-title">{{ t('ai.settings.masking') }}</span>
        </template>
        <el-form label-position="top">
          <el-form-item :label="t('ai.settings.maskingLevel')">
            <el-radio-group v-model="masking" class="masking-group">
              <el-radio v-for="lv in MASKING_LEVELS" :key="lv" :value="lv">
                {{ t(`ai.settings.masking_${lv}`) }}
              </el-radio>
            </el-radio-group>
          </el-form-item>
          <div class="field-tip field-tip--tight">{{ t('ai.settings.maskingTip') }}</div>
        </el-form>
      </el-card>
    </div>

    <el-card shadow="never" class="settings-card settings-card-wide">
      <template #header>
        <span class="card-title">{{ t('ai.settings.modelPrices') }}</span>
      </template>
      <div class="field-tip">{{ t('ai.settings.modelPricesTip') }}</div>
      <el-table :data="modelPrices" size="small" class="price-table">
        <el-table-column :label="t('ai.settings.priceModel')">
          <template #default="{ row }">
            <el-input v-model="row.model" :placeholder="t('ai.settings.priceModelPlaceholder')" />
          </template>
        </el-table-column>
        <el-table-column :label="t('ai.settings.priceInput')" width="180">
          <template #default="{ row }">
            <el-input-number v-model="row.input" :min="0" :max="1000" :precision="4" :step="0.1" controls-position="right" />
          </template>
        </el-table-column>
        <el-table-column :label="t('ai.settings.priceOutput')" width="180">
          <template #default="{ row }">
            <el-input-number v-model="row.output" :min="0" :max="1000" :precision="4" :step="0.1" controls-position="right" />
          </template>
        </el-table-column>
        <el-table-column width="70" align="center">
          <template #default="{ $index }">
            <el-button link type="danger" @click="removePriceRow($index)">
              {{ t('common.action.delete') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-button class="add-price" @click="addPriceRow">{{ t('ai.settings.addPrice') }}</el-button>
    </el-card>

    <el-card shadow="never" class="settings-card settings-card-wide">
      <template #header>
        <span class="card-title">{{ t('ai.settings.prompts') }}</span>
      </template>
      <div class="field-tip">{{ t('ai.settings.promptsTip') }}</div>
      <el-table :data="prompts" size="small" max-height="360">
        <el-table-column prop="name" :label="t('ai.settings.promptName')" width="160" />
        <el-table-column :label="t('ai.settings.promptFeature')" width="150">
          <template #default="{ row }">
            {{ t(`ai.feature.${row.feature}`) }}
          </template>
        </el-table-column>
        <el-table-column prop="version" :label="t('ai.settings.promptVersion')" width="80" align="center" />
        <el-table-column prop="systemPreview" :label="t('ai.settings.promptPreview')" show-overflow-tooltip />
      </el-table>
    </el-card>

    <div class="save-bar">
      <el-button type="primary" :loading="saving" @click="save">{{ t('ai.settings.save') }}</el-button>
    </div>
  </div>
</template>

<style scoped>
/* `.bs-page` 是 flex 列容器，el-card 自带 overflow:hidden（自动最小尺寸为 0），
   页面高度不够时卡片会被压扁并出现内部滚动条 —— 设置页一律不允许收缩。 */
.settings-card {
  flex: none;
  min-width: 0;
}

.card-title {
  font-weight: 600;
}

/* 配额 + 脱敏并排，窄屏自动回落单列 */
.settings-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(320px, 1fr));
  gap: var(--bs-layout-section-gap, 12px);
}

.field-grid {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(260px, 1fr));
  gap: 0 var(--bs-space-4, 16px);
}

.field-span-all {
  grid-column: 1 / -1;
}

/* 功能开关：横向铺开（原来 19 项纵向堆叠，页面大片留白） */
.feature-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(220px, 1fr));
  gap: var(--bs-space-2, 8px) var(--bs-space-3, 12px);
}

.feature-item {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: var(--bs-space-2, 8px);
  padding: var(--bs-space-2, 8px) var(--bs-space-3, 12px);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-md, 6px);
  background: var(--bs-color-bg-inset);
}

.feature-name {
  font-size: var(--bs-typography-font-size-sm, 13px);
  line-height: 1.4;
}

.masking-group {
  display: flex;
  flex-wrap: wrap;
  gap: var(--bs-space-2, 8px);
}

.card-actions {
  display: flex;
  justify-content: flex-end;
}

.field-tip {
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs, 12px);
  line-height: 1.6;
  margin-bottom: var(--bs-space-2);
}

.field-tip--tight {
  margin-top: var(--bs-space-1);
  margin-bottom: 0;
}

.price-table {
  margin-bottom: var(--bs-space-2);
}

.add-price {
  margin-top: var(--bs-space-1);
}

.save-bar {
  display: flex;
  justify-content: flex-end;
}
</style>
