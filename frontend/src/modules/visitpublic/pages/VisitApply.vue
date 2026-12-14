<script setup lang="ts">
/**
 * 对外预约表单（0.44.0）：微信打开即填，**单列 + 顶部标签 + 44px 触控高度 + 吸底提交**。
 *
 * 口径：
 * - 被访人**手填姓名**（不提供员工下拉，那等于对外暴露花名册），重名时补部门消歧；
 * - 单位走 `el-autocomplete` 联想（≥2 字符才请求、300ms 防抖 + 竞态守卫），**搜不到也能手填** ——
 *   刻意不改 `components/form/RemoteSelect.vue`（它的 `allowCreate` 是死 prop）；
 * - 带 `?invite=` 时预填并**锁定**被访人，令牌只在邀请校验通过后才随提交上送；
 * - 证件号 / 手机号只用于门岗核验，提交后出参一律掩码。
 */
import { computed, onMounted, reactive, ref } from 'vue'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import type { FormInstance, FormRules } from 'element-plus'
import StatusTag from '@/components/common/StatusTag.vue'
import { publicApplyVisit, publicCompanySuggest, publicInviteInfo, publicZoneOptions } from '@/api/visitPublic'
import type { PublicVisitApplyResult, PublicVisitZone } from '@/api/types'
import { rememberVisit } from '../recentTokens'

defineOptions({ name: 'VisitPublicApply' })

const { t } = useI18n()
const route = useRoute()
const router = useRouter()

const formRef = ref<FormInstance>()
const zones = ref<PublicVisitZone[]>([])
const submitting = ref(false)
const result = ref<PublicVisitApplyResult | null>(null)
/** 邀请令牌校验通过 → 被访人锁定只读 */
const inviteLocked = ref(false)
/** 带令牌但校验失败 → 提示后改为手填 */
const inviteInvalid = ref(false)

const VISITOR_TYPES = ['customer', 'regulator', 'supplier', 'courier', 'temp', 'outsourced', 'partner', 'staff']
const ID_TYPES = ['idcard', 'passport', 'hk_macau', 'other']

function pad(n: number) {
  return String(n).padStart(2, '0')
}

function fmt(d: Date) {
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}:00`
}

/** 默认：明天 09:00 到 11:00 */
function defaultTimes() {
  const start = new Date()
  start.setDate(start.getDate() + 1)
  start.setHours(9, 0, 0, 0)
  return { start: fmt(start), end: fmt(new Date(start.getTime() + 2 * 3600 * 1000)) }
}

const form = reactive({
  visitorName: '',
  phone: '',
  visitorCompany: '',
  visitorType: 'customer',
  idType: '',
  idNo: '',
  plateNo: '',
  companionCount: 0,
  companionNames: '',
  hostName: '',
  hostDept: '',
  purpose: '',
  zoneIds: [] as number[],
  planStart: defaultTimes().start,
  planEnd: defaultTimes().end,
  ndaSigned: false,
  remark: '',
})

const inviteToken = computed(() => String(route.query.invite || ''))

const rules = computed<FormRules>(() => ({
  visitorName: [{ required: true, message: t('common.form.required'), trigger: 'blur' }],
  phone: [{ required: true, message: t('common.form.required'), trigger: 'blur' }],
  visitorCompany: [{ required: true, message: t('common.form.required'), trigger: 'blur' }],
  purpose: [{ required: true, message: t('common.form.required'), trigger: 'blur' }],
  hostName: [{ required: true, message: t('common.form.required'), trigger: 'blur' }],
  zoneIds: [{ required: true, message: t('visitor.publicApply.apply.zoneRequired'), trigger: 'change' }],
  planStart: [{ required: true, message: t('common.form.required'), trigger: 'change' }],
  planEnd: [{ required: true, message: t('common.form.required'), trigger: 'change' }],
}))

const zoneOptions = computed(() =>
  zones.value.map((z) => ({
    value: z.id,
    label: z.zoneTypeText ? `${z.name} (${z.zoneTypeText})` : z.name,
  })),
)

const needNda = computed(() =>
  zones.value.some((z) => form.zoneIds.includes(z.id) && z.needNda),
)

/* ---------------- 单位联想 ---------------- */

let suggestSeq = 0
let suggestTimer: ReturnType<typeof setTimeout> | null = null

function queryCompanies(queryString: string, cb: (items: { value: string }[]) => void) {
  const q = (queryString || '').trim()
  if (q.length < 2) {
    cb([])
    return
  }
  const mine = ++suggestSeq
  if (suggestTimer) clearTimeout(suggestTimer)
  suggestTimer = setTimeout(async () => {
    try {
      const data = await publicCompanySuggest(q)
      if (mine !== suggestSeq) return // 慢响应覆盖了新输入
      cb((data.items ?? []).map((x) => ({ value: x.name })))
    } catch {
      if (mine === suggestSeq) cb([])
    }
  }, 300)
}

/* ---------------- 初始化 ---------------- */

async function loadZones() {
  try {
    const data = await publicZoneOptions()
    zones.value = data.items ?? []
  } catch {
    /* publicHttp 已提示；区域为空时提交会被后端拦下 */
  }
}

async function loadInvite() {
  if (!inviteToken.value) return
  try {
    const info = await publicInviteInfo(inviteToken.value)
    form.hostName = info.hostName || ''
    form.hostDept = info.hostDeptName || ''
    inviteLocked.value = true
  } catch {
    // 令牌失效：退回手填（错误提示由 publicHttp 给出）
    inviteInvalid.value = true
  }
}

onMounted(async () => {
  await Promise.all([loadZones(), loadInvite()])
})

/* ---------------- 提交 ---------------- */

const PHONE_RE = /^1[3-9]\d{9}$/

async function submit() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) {
    ElMessage.warning(t('visitor.publicApply.apply.required'))
    return
  }
  if (!PHONE_RE.test(form.phone.trim())) {
    ElMessage.warning(t('visitor.publicApply.apply.phoneInvalid'))
    return
  }
  if (!form.planStart || !form.planEnd || form.planEnd <= form.planStart) {
    ElMessage.warning(t('visitor.publicApply.apply.timeInvalid'))
    return
  }
  if (needNda.value && !form.ndaSigned) {
    ElMessage.warning(t('visitor.publicApply.apply.ndaTip'))
    return
  }

  submitting.value = true
  try {
    const res = await publicApplyVisit({
      visitorName: form.visitorName.trim(),
      phone: form.phone.trim(),
      visitorCompany: form.visitorCompany.trim(),
      visitorType: form.visitorType,
      idType: form.idType,
      idNo: form.idNo.trim(),
      plateNo: form.plateNo.trim(),
      companionCount: form.companionCount,
      companionNames: form.companionNames.trim(),
      hostName: form.hostName.trim(),
      hostDept: form.hostDept.trim(),
      purpose: form.purpose.trim(),
      zoneIds: form.zoneIds,
      planStart: form.planStart,
      planEnd: form.planEnd,
      ndaSigned: form.ndaSigned,
      remark: form.remark.trim(),
      // 令牌只在校验通过时上送；失效后按手填走（后端不再收到 inviteToken）
      inviteToken: inviteLocked.value ? inviteToken.value : undefined,
    })
    result.value = res
    rememberVisit({ visitNo: res.visitNo, token: res.token })
  } catch {
    /* publicHttp 已提示（限流 / 被访人不存在 / 区域不可申请等） */
  } finally {
    submitting.value = false
  }
}

async function copyNo() {
  const no = result.value?.visitNo || ''
  try {
    await navigator.clipboard.writeText(no)
    ElMessage.success(t('visitor.publicApply.success.copied'))
  } catch {
    await ElMessageBox.alert(no, t('visitor.publicApply.success.visitNo'))
  }
}

function viewMy() {
  router.push({ path: '/v/my', query: { token: result.value?.token || '' } })
}
</script>

<template>
  <div class="vp-apply">
    <!-- 提交成功：单号要留得住，微信里最容易丢的就是这一行 -->
    <section v-if="result" class="vp-card vp-success">
      <div class="vp-success-icon">✓</div>
      <h1 class="vp-success-title">{{ t('visitor.publicApply.success.title') }}</h1>
      <div class="vp-success-no-label">{{ t('visitor.publicApply.success.visitNo') }}</div>
      <div class="vp-success-no">{{ result.visitNo }}</div>
      <el-button class="vp-block-btn" @click="copyNo">
        {{ t('visitor.publicApply.success.copy') }}
      </el-button>
      <el-button type="primary" size="large" class="vp-block-btn" @click="viewMy">
        {{ t('visitor.publicApply.success.view') }}
      </el-button>
      <p class="vp-success-tip">{{ t('visitor.publicApply.success.tip') }}</p>
      <p class="vp-success-status">
        <StatusTag :status="result.status" i18n-prefix="visitor.visit.status" />
        <span>{{ t('visitor.publicApply.success.waiting') }}</span>
      </p>
    </section>

    <template v-else>
      <h1 class="vp-page-title">{{ t('visitor.publicApply.apply.title') }}</h1>

      <el-alert
        v-if="inviteLocked"
        type="info"
        :title="t('visitor.publicApply.apply.inviteLocked')"
        :closable="false"
        class="vp-alert"
      />
      <el-alert
        v-if="inviteInvalid"
        type="warning"
        :title="t('visitor.publicApply.invite.invalid')"
        :closable="false"
        class="vp-alert"
      />

      <el-form
        ref="formRef"
        :model="form"
        :rules="rules"
        label-position="top"
        class="vp-form"
      >
        <!-- 基础必填 -->
        <section class="vp-card">
          <h2 class="vp-group-title">{{ t('visitor.publicApply.apply.groupBasic') }}</h2>
          <el-form-item :label="t('visitor.publicApply.apply.visitorName')" prop="visitorName">
            <el-input
              v-model="form.visitorName"
              :placeholder="t('visitor.publicApply.apply.visitorNamePlaceholder')"
              maxlength="64"
              clearable
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.phone')" prop="phone">
            <el-input
              v-model="form.phone"
              type="tel"
              inputmode="tel"
              enterkeyhint="next"
              maxlength="11"
              :placeholder="t('visitor.publicApply.apply.phonePlaceholder')"
              clearable
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.visitorCompany')" prop="visitorCompany">
            <el-autocomplete
              v-model="form.visitorCompany"
              :fetch-suggestions="queryCompanies"
              :placeholder="t('visitor.publicApply.apply.companyPlaceholder')"
              maxlength="128"
              clearable
              style="width: 100%"
            />
            <div class="vp-field-hint">{{ t('visitor.publicApply.apply.companyHint') }}</div>
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.visitorType')">
            <el-select v-model="form.visitorType" style="width: 100%">
              <el-option
                v-for="vt in VISITOR_TYPES"
                :key="vt"
                :value="vt"
                :label="t(`visitor.publicApply.apply.visitorTypeOptions.${vt}`)"
              />
            </el-select>
          </el-form-item>
        </section>

        <!-- 来访信息 -->
        <section class="vp-card">
          <h2 class="vp-group-title">{{ t('visitor.publicApply.apply.groupVisit') }}</h2>
          <el-form-item :label="t('visitor.publicApply.apply.hostName')" prop="hostName">
            <el-input
              v-model="form.hostName"
              :readonly="inviteLocked"
              :placeholder="t('visitor.publicApply.apply.hostNamePlaceholder')"
              maxlength="64"
              clearable
            />
            <div class="vp-field-hint">{{ t('visitor.publicApply.apply.hostDeptHint') }}</div>
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.hostDept')">
            <el-input
              v-model="form.hostDept"
              :readonly="inviteLocked"
              :placeholder="t('visitor.publicApply.apply.hostDeptPlaceholder')"
              maxlength="128"
              clearable
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.purpose')" prop="purpose">
            <el-input
              v-model="form.purpose"
              type="textarea"
              :rows="2"
              maxlength="255"
              show-word-limit
              :placeholder="t('visitor.publicApply.apply.purposePlaceholder')"
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.zoneIds')" prop="zoneIds">
            <el-select
              v-model="form.zoneIds"
              multiple
              collapse-tags
              collapse-tags-tooltip
              :placeholder="t('visitor.publicApply.apply.zonePlaceholder')"
              style="width: 100%"
            >
              <el-option
                v-for="z in zoneOptions"
                :key="z.value"
                :value="z.value"
                :label="z.label"
              />
            </el-select>
          </el-form-item>
          <el-form-item v-if="needNda" label=" ">
            <el-alert
              type="warning"
              :title="t('visitor.publicApply.apply.ndaTip')"
              :closable="false"
              class="vp-alert"
            />
            <el-checkbox v-model="form.ndaSigned" class="vp-nda">
              {{ t('visitor.publicApply.apply.nda') }}
            </el-checkbox>
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.planStart')" prop="planStart">
            <el-date-picker
              v-model="form.planStart"
              type="datetime"
              value-format="YYYY-MM-DD HH:mm:ss"
              format="YYYY-MM-DD HH:mm"
              style="width: 100%"
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.planEnd')" prop="planEnd">
            <el-date-picker
              v-model="form.planEnd"
              type="datetime"
              value-format="YYYY-MM-DD HH:mm:ss"
              format="YYYY-MM-DD HH:mm"
              style="width: 100%"
            />
          </el-form-item>
        </section>

        <!-- 证件信息 -->
        <section class="vp-card">
          <h2 class="vp-group-title">{{ t('visitor.publicApply.apply.groupId') }}</h2>
          <el-form-item :label="t('visitor.publicApply.apply.idType')">
            <el-select v-model="form.idType" clearable style="width: 100%">
              <el-option
                v-for="it in ID_TYPES"
                :key="it"
                :value="it"
                :label="t(`visitor.publicApply.apply.idTypeOptions.${it}`)"
              />
            </el-select>
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.idNo')">
            <el-input
              v-model="form.idNo"
              inputmode="numeric"
              maxlength="64"
              :placeholder="t('visitor.publicApply.apply.idNoPlaceholder')"
              clearable
            />
          </el-form-item>
        </section>

        <!-- 车辆与同行 -->
        <section class="vp-card">
          <h2 class="vp-group-title">{{ t('visitor.publicApply.apply.groupVehicle') }}</h2>
          <el-form-item :label="t('visitor.publicApply.apply.plateNo')">
            <el-input
              v-model="form.plateNo"
              maxlength="32"
              :placeholder="t('visitor.publicApply.apply.plateNoPlaceholder')"
              clearable
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.companionCount')">
            <el-input-number v-model="form.companionCount" :min="0" :max="20" style="width: 100%" />
          </el-form-item>
          <el-form-item v-if="form.companionCount > 0" :label="t('visitor.publicApply.apply.companionNames')">
            <el-input
              v-model="form.companionNames"
              maxlength="500"
              :placeholder="t('visitor.publicApply.apply.companionNamesPlaceholder')"
              clearable
            />
          </el-form-item>
          <el-form-item :label="t('visitor.publicApply.apply.remark')">
            <el-input
              v-model="form.remark"
              type="textarea"
              :rows="2"
              maxlength="500"
              :placeholder="t('visitor.publicApply.apply.remarkPlaceholder')"
            />
          </el-form-item>
        </section>

        <div class="vp-submit-bar">
          <el-button
            type="primary"
            size="large"
            class="vp-block-btn"
            :loading="submitting"
            @click="submit"
          >
            {{ submitting ? t('visitor.publicApply.apply.submitting') : t('visitor.publicApply.apply.submit') }}
          </el-button>
        </div>
      </el-form>
    </template>
  </div>
</template>

<style scoped>
.vp-apply {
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

.vp-group-title {
  margin: 0 0 var(--bs-space-3);
  font-size: var(--bs-typography-font-size-md);
  font-weight: 600;
  color: var(--bs-color-fg-default);
}

.vp-form {
  display: flex;
  flex-direction: column;
  gap: var(--bs-layout-section-gap);
}

.vp-field-hint {
  margin-top: var(--bs-space-1);
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.vp-alert {
  margin-bottom: var(--bs-space-2);
}

.vp-nda {
  min-height: 44px;
  white-space: normal;
}

.vp-submit-bar {
  position: sticky;
  bottom: 0;
  z-index: 10;
  padding: var(--bs-space-3) 0 calc(var(--bs-space-3) + env(safe-area-inset-bottom));
  background: var(--bs-color-bg-surface);
  border-top: 1px solid var(--bs-color-border-subtle);
}

.vp-block-btn {
  width: 100%;
  min-height: 48px;
}

/* 触控热区：输入 / 选择控件不低于 44px */
.vp-form :deep(.el-input__wrapper),
.vp-form :deep(.el-select__wrapper),
.vp-form :deep(.el-textarea__inner) {
  min-height: 44px;
}

.vp-success {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: var(--bs-space-3);
  text-align: center;
}

.vp-success-icon {
  width: 56px;
  height: 56px;
  line-height: 56px;
  border-radius: var(--bs-radius-full);
  background: var(--bs-color-semantic-success-soft);
  color: var(--bs-color-semantic-success);
  font-size: var(--bs-typography-font-size-xl);
}

.vp-success-title {
  margin: 0;
  font-size: var(--bs-typography-font-size-lg);
  color: var(--bs-color-fg-default);
}

.vp-success-no-label {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.vp-success-no {
  font-size: var(--bs-typography-font-size-xxl);
  font-weight: 600;
  color: var(--bs-color-fg-default);
  word-break: break-all;
}

.vp-success-tip {
  margin: 0;
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.vp-success-status {
  display: flex;
  align-items: center;
  justify-content: center;
  gap: var(--bs-space-2);
  margin: 0;
  font-size: var(--bs-typography-font-size-sm);
  color: var(--bs-color-fg-secondary);
}
</style>
