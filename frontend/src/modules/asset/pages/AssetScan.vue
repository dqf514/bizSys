<script setup lang="ts">
/**
 * 扫码直达（0.48.0）：一物一档摘要。
 *
 * **必须登录**（后端不提供免登录版）—— 资源台账含责任人 / 位置 / 部门等内部信息。
 * 资产标签二维码的载荷就是本页的 `?code=`，扫枪 / 手机扫码后直接落到这里。
 */
import { onMounted, reactive } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { scanResource } from '@/api/resource'
import type { ResourceScanSummary } from '@/api/types'

defineOptions({ name: 'AssetScan' })

const NS = 'asset.resourceScan'
const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const state = reactive({
  code: '',
  loading: false,
  data: null as ResourceScanSummary | null,
})

async function search() {
  const code = state.code.trim()
  if (!code) return
  state.loading = true
  try {
    state.data = await scanResource(code)
  } catch {
    state.data = null
  } finally {
    state.loading = false
  }
}

function statusText(code: string): string {
  const key = `${NS}.status.${code}`
  return t(key) === key ? code : t(key)
}

onMounted(() => {
  const code = String(route.query.code ?? '')
  if (code) {
    state.code = code
    void search()
  }
})
</script>

<template>
  <div class="bs-page bs-page--scroll">
    <div class="bs-page-card scan-card">
      <div class="scan-bar">
        <el-input
          v-model="state.code"
          :placeholder="t(`${NS}.placeholder`)"
          clearable
          @keyup.enter="search"
        />
        <el-button type="primary" :loading="state.loading" @click="search">{{ t(`${NS}.search`) }}</el-button>
      </div>

      <el-alert v-if="state.data?.aliasOf" type="info" :closable="false" class="scan-alias">
        {{ t(`${NS}.aliasOf`, { code: state.data.aliasOf }) }}
      </el-alert>

      <div v-if="state.data" v-loading="state.loading" class="scan-body">
        <div class="scan-title">{{ state.data.resource.name || state.data.resource.code }}</div>
        <el-descriptions :column="2" border size="small">
          <el-descriptions-item :label="t(`${NS}.field.code`)">{{ state.data.resource.code || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.legacy_code`)">{{ state.data.resource.legacyCode || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.object_type`)">{{ state.data.resource.objectType || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.status`)">{{ statusText(state.data.resource.status) }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.dept_name`)">{{ state.data.resource.deptName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.location`)">{{ state.data.resource.location || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.custodian_name`)">{{ state.data.resource.custodianName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.metrology_status`)">{{ state.data.resource.metrologyStatus || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.next_calibration_date`)">
            {{ state.data.resource.nextCalibrationDate || '-' }}
          </el-descriptions-item>
        </el-descriptions>

        <div class="scan-section">{{ t(`${NS}.instruments`) }}</div>
        <el-table :data="state.data.instruments" size="small" border>
          <el-table-column prop="instrumentNo" :label="t(`${NS}.field.instrument_no`)" min-width="150" />
          <el-table-column prop="instrumentName" :label="t(`${NS}.field.instrument_name`)" min-width="150" />
          <el-table-column prop="status" :label="t(`${NS}.field.instrument_status`)" width="110" />
          <el-table-column prop="nextDate" :label="t(`${NS}.field.next_date`)" width="120" />
        </el-table>

        <div class="scan-section">{{ t(`${NS}.cert`) }}</div>
        <el-descriptions v-if="state.data.latestCert" :column="2" border size="small">
          <el-descriptions-item :label="t(`${NS}.field.cert_no`)">{{ state.data.latestCert.certNo }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.version`)">{{ state.data.latestCert.version }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.conclusion`)">{{ state.data.latestCert.conclusion || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.agency_name`)">{{ state.data.latestCert.agencyName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.issue_date`)">{{ state.data.latestCert.issueDate || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="t(`${NS}.field.valid_to`)">{{ state.data.latestCert.validTo || '-' }}</el-descriptions-item>
        </el-descriptions>
        <el-empty v-else :description="t(`${NS}.noCert`)" :image-size="60" />

        <div class="scan-actions">
          <el-button type="primary" @click="router.push('/asset/resources')">{{ t(`${NS}.openConsole`) }}</el-button>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.scan-card {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.scan-bar {
  display: flex;
  gap: 8px;
}

.scan-alias {
  flex: none;
}

.scan-body {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.scan-title {
  font-size: 18px;
  font-weight: 600;
}

.scan-section {
  margin-top: 4px;
  font-weight: 600;
}

.scan-actions {
  display: flex;
  justify-content: flex-end;
}
</style>
