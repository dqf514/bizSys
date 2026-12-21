<script setup lang="ts">
/**
 * 货运登记查询（对外免登录，0.87.0）：凭令牌看状态；无令牌时凭「单号 + 手机号」换令牌。
 * 接车前可自助取消。
 */
import { onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { publicCancelFreight, publicLookupFreight, publicMyFreight } from '@/api/freightPublic'
import { loadRecentFreights, rememberFreight, type RecentFreight } from '../freightTokens'
import type { PublicFreight } from '@/api/types'

defineOptions({ name: 'FreightPublicMy' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const token = ref(String(route.query.token || ''))
const freight = ref<PublicFreight | null>(null)
const loading = ref(false)
const lookupForm = reactive({ freightNo: '', phone: '' })
const lookupMode = ref(false)
const recent = ref<RecentFreight[]>([])

const PHONE_RE = /^1[3-9]\d{9}$/

async function load() {
  if (!token.value) {
    lookupMode.value = true
    return
  }
  loading.value = true
  try {
    freight.value = await publicMyFreight(token.value)
    rememberFreight({ freightNo: freight.value.freightNo, token: token.value })
    recent.value = loadRecentFreights()
    lookupMode.value = false
  } catch {
    /* publicHttp 已提示 */
  } finally {
    loading.value = false
  }
}

async function lookup() {
  const no = lookupForm.freightNo.trim()
  const phone = lookupForm.phone.trim()
  if (!no || !phone) {
    ElMessage.warning(t('visitor.publicApply.apply.required'))
    return
  }
  if (!PHONE_RE.test(phone)) {
    ElMessage.warning(t('visitor.publicApply.apply.phoneInvalid'))
    return
  }
  loading.value = true
  try {
    const res = await publicLookupFreight(no, phone)
    token.value = res.token
    rememberFreight({ freightNo: res.freightNo, token: res.token })
    await load()
  } catch {
    /* publicHttp 已提示（单号或手机号不正确） */
  } finally {
    loading.value = false
  }
}

async function cancel() {
  try {
    await ElMessageBox.confirm(t('visitor.publicFreight.my.cancelConfirm'), t('visitor.publicFreight.my.cancel'), {
      type: 'warning',
    })
  } catch {
    return
  }
  try {
    await publicCancelFreight(token.value)
    ElMessage.success(t('common.message.saveSuccess'))
    await load()
  } catch {
    /* publicHttp 已提示 */
  }
}

function openRecent(item: RecentFreight) {
  token.value = item.token
  void load()
}

onMounted(() => {
  recent.value = loadRecentFreights()
  void load()
})
</script>

<template>
  <div class="vp-freight-my">
    <h1 class="vp-page-title">{{ t('visitor.publicFreight.my.title') }}</h1>

    <section v-loading="loading" class="vp-card">
      <template v-if="freight">
        <el-descriptions :column="1" border>
          <el-descriptions-item :label="t('visitor.freight.freightNo')">{{ freight.freightNo }}</el-descriptions-item>
          <el-descriptions-item :label="t('visitor.publicFreight.my.status')">
            <el-tag size="small" :type="freight.status === 'registered' ? 'warning' : freight.status === 'escorted' ? 'primary' : freight.status === 'left' ? 'success' : 'info'">
              {{ freight.statusText }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="t('visitor.freight.shipperCompany')">{{ freight.shipperCompany }}</el-descriptions-item>
          <el-descriptions-item :label="t('visitor.freight.goodsName')">{{ freight.goodsName }}</el-descriptions-item>
          <el-descriptions-item :label="t('visitor.freight.plateNo')">{{ freight.plateNo }}</el-descriptions-item>
          <el-descriptions-item :label="t('visitor.freight.receiverName')">{{ freight.receiverName }}</el-descriptions-item>
          <el-descriptions-item v-if="freight.escortedAt" :label="t('visitor.publicFreight.my.escortedAt')">
            {{ freight.escortedAt }}
          </el-descriptions-item>
          <el-descriptions-item v-if="freight.leftAt" :label="t('visitor.publicFreight.my.leftAt')">
            {{ freight.leftAt }}
          </el-descriptions-item>
        </el-descriptions>
        <div class="vp-field-hint">{{ t('visitor.publicFreight.my.hint') }}</div>
        <el-button v-if="freight.canCancel" type="danger" plain size="large" class="vp-block-btn" @click="cancel">
          {{ t('visitor.publicFreight.my.cancel') }}
        </el-button>
      </template>

      <!-- 无令牌：单号 + 手机号换令牌（本机最近登记可直接点开） -->
      <template v-else>
        <div v-if="recent.length" class="vp-recent">
          <div class="vp-field-hint">{{ t('visitor.publicFreight.my.recent') }}</div>
          <button
            v-for="item in recent"
            :key="item.freightNo"
            type="button"
            class="vp-recent-row"
            @click="openRecent(item)"
          >
            {{ item.freightNo }}
          </button>
        </div>
        <el-form label-position="top">
          <el-form-item :label="t('visitor.publicFreight.my.freightNo')">
            <el-input v-model="lookupForm.freightNo" maxlength="32" clearable />
          </el-form-item>
          <el-form-item :label="t('visitor.publicFreight.my.phone')">
            <el-input
              v-model="lookupForm.phone"
              type="tel"
              inputmode="tel"
              maxlength="11"
              clearable
              @keyup.enter="lookup"
            />
          </el-form-item>
          <el-button type="primary" size="large" class="vp-block-btn" :loading="loading" @click="lookup">
            {{ t('visitor.publicFreight.my.lookup') }}
          </el-button>
        </el-form>
      </template>
    </section>

    <el-button class="vp-block-btn" @click="router.push('/v')">{{ t('common.action.back') }}</el-button>
  </div>
</template>

<style scoped>
.vp-freight-my {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-page-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-xl);
  color: var(--bs-color-fg-default);
  text-align: center;
}

.vp-card {
  padding: var(--bs-space-4);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
}

.vp-block-btn {
  width: 100%;
  min-height: 48px;
  margin-top: var(--bs-space-3);
}

.vp-field-hint {
  margin-top: var(--bs-space-2);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}

.vp-recent {
  margin-bottom: var(--bs-space-3);
}

.vp-recent-row {
  display: block;
  width: 100%;
  min-height: 44px;
  padding: var(--bs-space-2) 0;
  background: transparent;
  border: none;
  border-top: 1px solid var(--bs-color-border-subtle);
  color: var(--bs-color-fg-default);
  font-size: var(--bs-typography-font-size-md);
  text-align: left;
  cursor: pointer;
}
</style>
