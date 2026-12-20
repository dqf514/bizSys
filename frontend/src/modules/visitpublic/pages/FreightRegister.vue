<script setup lang="ts">
/**
 * 货运车辆登记（对外免登录，0.87.0）：发货人在双墩路大门扫码填写 ——
 * 发货单位 / 运输物品 / 接收人 / 货车车牌。提交后通知接收人前来接车；
 * 司机证件与手机在门卫处留存，车辆不得直接进入园区。
 */
import { reactive, ref } from 'vue'
import { useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage } from 'element-plus'
import { publicRegisterFreight } from '@/api/freightPublic'
import { rememberFreight } from '../freightTokens'

defineOptions({ name: 'FreightPublicRegister' })

const { t } = useI18n()
const router = useRouter()

const submitting = ref(false)
const done = ref<{ freightNo: string; token: string } | null>(null)
const form = reactive({
  shipperCompany: '',
  shipperName: '',
  shipperPhone: '',
  goodsName: '',
  receiverName: '',
  receiverDept: '',
  plateNo: '',
  driverName: '',
  driverPhone: '',
  remark: '',
})

const PHONE_RE = /^1[3-9]\d{9}$/

async function submit() {
  if (!form.shipperCompany.trim() || !form.goodsName.trim() || !form.receiverName.trim() || !form.plateNo.trim()) {
    ElMessage.warning(t('visitor.publicFreight.register.required'))
    return
  }
  const phone = form.shipperPhone.trim()
  if (!PHONE_RE.test(phone)) {
    ElMessage.warning(t('visitor.publicApply.apply.phoneInvalid'))
    return
  }
  submitting.value = true
  try {
    const res = await publicRegisterFreight({
      shipperCompany: form.shipperCompany.trim(),
      shipperName: form.shipperName.trim(),
      shipperPhone: phone,
      goodsName: form.goodsName.trim(),
      receiverName: form.receiverName.trim(),
      receiverDept: form.receiverDept.trim(),
      plateNo: form.plateNo.trim(),
      driverName: form.driverName.trim(),
      driverPhone: form.driverPhone.trim(),
      remark: form.remark.trim(),
    })
    rememberFreight({ freightNo: res.freightNo, token: res.token })
    done.value = { freightNo: res.freightNo, token: res.token }
  } catch {
    /* publicHttp 已提示（接收人不存在 / 重名 / 限流） */
  } finally {
    submitting.value = false
  }
}
</script>

<template>
  <div class="vp-freight">
    <h1 class="vp-page-title">{{ t('visitor.publicFreight.register.title') }}</h1>

    <!-- 提交成功：单号 + 查看入口 -->
    <section v-if="done" class="vp-card vp-success">
      <el-result :title="t('visitor.publicFreight.register.successTitle')" :sub-title="t('visitor.publicFreight.register.successSub')" icon="success">
        <template #extra>
          <div class="vp-success-no">{{ done.freightNo }}</div>
          <el-button type="primary" size="large" class="vp-block-btn" @click="router.push({ path: '/v/freight/my', query: { token: done.token } })">
            {{ t('visitor.publicFreight.register.viewStatus') }}
          </el-button>
          <el-button size="large" class="vp-block-btn" @click="router.push('/v')">
            {{ t('common.action.back') }}
          </el-button>
        </template>
      </el-result>
      <div class="vp-field-hint">{{ t('visitor.publicFreight.register.successHint') }}</div>
    </section>

    <!-- 登记表单 -->
    <section v-else class="vp-card">
      <el-form label-position="top" class="vp-form">
        <el-form-item :label="t('visitor.publicFreight.register.shipperCompany')" required>
          <el-input v-model="form.shipperCompany" maxlength="128" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.goodsName')" required>
          <el-input v-model="form.goodsName" maxlength="255" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.receiverName')" required>
          <el-input v-model="form.receiverName" maxlength="64" clearable />
          <div class="vp-field-hint">{{ t('visitor.publicFreight.register.receiverHint') }}</div>
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.receiverDept')">
          <el-input v-model="form.receiverDept" maxlength="128" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.plateNo')" required>
          <el-input v-model="form.plateNo" maxlength="32" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.shipperPhone')" required>
          <el-input v-model="form.shipperPhone" type="tel" inputmode="tel" maxlength="11" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.shipperName')">
          <el-input v-model="form.shipperName" maxlength="64" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.driverName')">
          <el-input v-model="form.driverName" maxlength="64" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.driverPhone')">
          <el-input v-model="form.driverPhone" type="tel" inputmode="tel" maxlength="11" clearable />
        </el-form-item>
        <el-form-item :label="t('visitor.publicFreight.register.remark')">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
        </el-form-item>
        <el-button type="primary" size="large" class="vp-block-btn" :loading="submitting" @click="submit">
          {{ t('visitor.publicFreight.register.submit') }}
        </el-button>
      </el-form>
      <div class="vp-field-hint">{{ t('visitor.publicFreight.register.tip') }}</div>
    </section>

    <el-button class="vp-block-btn" @click="router.push('/v')">{{ t('common.action.back') }}</el-button>
  </div>
</template>

<style scoped>
.vp-freight {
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

.vp-success {
  text-align: center;
}

.vp-success-no {
  margin-bottom: var(--bs-space-3);
  font-size: var(--bs-typography-font-size-lg);
  font-weight: 600;
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.vp-block-btn {
  width: 100%;
  min-height: 48px;
}

.vp-field-hint {
  margin-top: var(--bs-space-1);
  color: var(--bs-color-fg-muted);
  font-size: var(--bs-typography-font-size-xs);
}
</style>
