<script setup lang="ts">
/**
 * 凭「预约单号 + 手机号」换查询令牌（0.44.0）。
 *
 * 后端对「单号不存在」与「手机号不符」回同一个错误（防单号枚举），这里不做任何区分提示。
 */
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { publicLookupVisit } from '@/api/visitPublic'
import { rememberVisit } from '../recentTokens'

defineOptions({ name: 'VisitPublicQuery' })

const { t } = useI18n()
const router = useRouter()

const submitting = ref(false)
const form = reactive({ visitNo: '', phone: '' })

const PHONE_RE = /^1[3-9]\d{9}$/

async function submit() {
  const visitNo = form.visitNo.trim()
  const phone = form.phone.trim()
  if (!visitNo || !phone) {
    ElMessage.warning(t('visitor.publicApply.apply.required'))
    return
  }
  if (!PHONE_RE.test(phone)) {
    ElMessage.warning(t('visitor.publicApply.apply.phoneInvalid'))
    return
  }
  submitting.value = true
  try {
    const res = await publicLookupVisit(visitNo, phone)
    rememberVisit({ visitNo: res.visitNo, token: res.token })
    router.push({ path: '/v/my', query: { token: res.token } })
  } catch {
    /* publicHttp 已提示（单号或手机号不正确 / 查询过于频繁） */
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="vp-query">
    <h1 class="vp-page-title">{{ t('visitor.publicApply.query.title') }}</h1>

    <section class="vp-card">
      <el-form label-position="top" class="vp-form">
        <el-form-item :label="t('visitor.publicApply.query.visitNo')">
          <el-input
            v-model="form.visitNo"
            maxlength="32"
            clearable
            :placeholder="t('visitor.publicApply.success.visitNo')"
          />
        </el-form-item>
        <el-form-item :label="t('visitor.publicApply.query.phone')">
          <el-input
            v-model="form.phone"
            type="tel"
            inputmode="tel"
            enterkeyhint="search"
            maxlength="11"
            clearable
            :placeholder="t('visitor.publicApply.query.tip')"
            @keyup.enter="submit"
          />
        </el-form-item>
        <el-button
          type="primary"
          size="large"
          class="vp-block-btn"
          :loading="submitting"
          @click="submit"
        >
          {{ t('visitor.publicApply.query.submit') }}
        </el-button>
      </el-form>
      <div class="vp-field-hint">{{ t('visitor.publicApply.query.tip') }}</div>
    </section>

    <el-button class="vp-block-btn" @click="router.push('/v')">
      {{ t('common.action.back') }}
    </el-button>
  </div>
</template>

<style scoped>
.vp-query {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-page-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  color: var(--bs-color-fg-default);
}

.vp-card {
  padding: var(--bs-space-4);
  background: var(--bs-color-bg-surface);
  border: 1px solid var(--bs-color-border-subtle);
  border-radius: var(--bs-radius-lg);
}

.vp-form :deep(.el-input__wrapper) {
  min-height: 44px;
}

.vp-field-hint {
  margin-top: var(--bs-space-2);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.vp-block-btn {
  width: 100%;
  min-height: 48px;
}
</style>
