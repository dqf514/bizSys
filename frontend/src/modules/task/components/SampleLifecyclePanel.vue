<script setup lang="ts">
import { onMounted, reactive, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { ElMessage, ElMessageBox } from 'element-plus'
import { request } from '@/api/http'

defineOptions({ name: 'SampleLifecyclePanel' })

const props = defineProps<{ sampleId: number }>()

const { t } = useI18n()
const NS = 'task.sample.lifecycle'

const loading = ref(false)
const info = ref<Record<string, unknown> | null>(null)
const form = reactive({
  ownerType: 'customer',
  storageCondition: '',
  retentionUntil: '',
  destructiveAllowed: false,
})
const destroyIdInput = ref<number | undefined>(undefined)

async function load() {
  if (!props.sampleId) return
  loading.value = true
  try {
    const d = await request<Record<string, unknown>>({
      url: `/task/samples/${props.sampleId}/lifecycle`,
      method: 'get',
    })
    info.value = d
    form.ownerType = String(d.ownerType || 'customer')
    form.storageCondition = String(d.storageCondition || '')
    form.retentionUntil = String(d.retentionUntil || '')
    form.destructiveAllowed = Boolean(d.destructiveAllowed)
  } catch {
    info.value = null
  } finally {
    loading.value = false
  }
}

watch(() => props.sampleId, () => void load(), { immediate: true })
onMounted(() => void load())

async function save() {
  loading.value = true
  try {
    await request({
      url: `/task/samples/${props.sampleId}/lifecycle`,
      method: 'put',
      data: { ...form },
    })
    ElMessage.success(t('common.message.saveSuccess'))
    await load()
  } catch {
    /* http notified */
  } finally {
    loading.value = false
  }
}

async function destructiveCheck() {
  let note = ''
  if (!form.destructiveAllowed) {
    try {
      const { value } = await ElMessageBox.prompt(t(`${NS}.destructivePrompt`), t(`${NS}.destructiveBtn`), {
        inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.reasonRequired`)),
      })
      note = value.trim()
    } catch {
      return
    }
  }
  try {
    const res = await request<{ allowed: boolean; mode: string }>({
      url: `/task/samples/${props.sampleId}/destructive-check`,
      method: 'post',
      data: { note },
    })
    ElMessage.success(t(`${NS}.destructiveOk`, { mode: res.mode }))
  } catch {
    /* http notified */
  }
}

async function doReturn() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.returnPrompt`), t(`${NS}.returnBtn`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.reasonRequired`)),
    })
    await request({
      url: `/task/samples/${props.sampleId}/dispose`,
      method: 'post',
      data: { mode: 'return', note: value.trim() },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* cancelled */
  }
}

async function createDestroyDraft() {
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.destroyPrompt`), t(`${NS}.createDestroyDraft`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.reasonRequired`)),
    })
    const res = await request<{ destroyDraft?: { id: number; destroyNo: string } }>({
      url: `/task/samples/${props.sampleId}/dispose`,
      method: 'post',
      data: { mode: 'destroy', note: value.trim() },
    })
    if (res.destroyDraft) {
      destroyIdInput.value = res.destroyDraft.id
      ElMessage.success(t(`${NS}.destroyDraftCreated`, { no: res.destroyDraft.destroyNo }))
    }
    await load()
  } catch {
    /* cancelled */
  }
}

async function confirmByDestroyId() {
  if (!destroyIdInput.value) return
  try {
    const { value } = await ElMessageBox.prompt(t(`${NS}.confirmDestroyPrompt`), t(`${NS}.confirmDestroyBtn`), {
      inputValidator: (v) => (v && v.trim() ? true : t(`${NS}.reasonRequired`)),
    })
    await request({
      url: `/task/samples/${props.sampleId}/dispose`,
      method: 'post',
      data: { mode: 'destroy', destroyId: destroyIdInput.value, note: value.trim() },
    })
    ElMessage.success(t('common.message.operationSuccess'))
    await load()
  } catch {
    /* http notified or cancelled */
  }
}
</script>

<template>
  <div v-loading="loading" class="sl-panel">
    <el-alert
      v-if="info?.disposedAt"
      :title="t(`${NS}.disposedBanner`, { at: String(info.disposedAt) })"
      type="success"
      :closable="false"
      class="sl-alert"
    />
    <el-form label-position="top">
      <el-form-item :label="t(`${NS}.ownerType`)">
        <el-select v-model="form.ownerType" style="width: 100%" :disabled="Boolean(info?.disposedAt)">
          <el-option :label="t(`${NS}.ownerCustomer`)" value="customer" />
          <el-option :label="t(`${NS}.ownerCompany`)" value="company" />
        </el-select>
      </el-form-item>
      <el-form-item :label="t(`${NS}.storageCondition`)">
        <el-input v-model="form.storageCondition" maxlength="255" :disabled="Boolean(info?.disposedAt)" />
      </el-form-item>
      <el-form-item :label="t(`${NS}.retentionUntil`)">
        <el-date-picker v-model="form.retentionUntil" type="date" value-format="YYYY-MM-DD" style="width: 100%" :disabled="Boolean(info?.disposedAt)" />
      </el-form-item>
      <el-form-item>
        <el-checkbox v-model="form.destructiveAllowed" :disabled="Boolean(info?.disposedAt)">{{ t(`${NS}.destructiveAllowed`) }}</el-checkbox>
      </el-form-item>
      <el-button v-permission="'task:edit'" type="primary" size="small" :disabled="Boolean(info?.disposedAt)" @click="save">
        {{ t('common.action.save') }}
      </el-button>
    </el-form>

    <el-divider />

    <div class="sec-title">{{ t(`${NS}.destructiveTitle`) }}</div>
    <el-button v-permission="'task:edit'" size="small" plain :disabled="Boolean(info?.disposedAt)" @click="destructiveCheck">
      {{ t(`${NS}.destructiveBtn`) }}
    </el-button>

    <el-divider />

    <div class="sec-title">{{ t(`${NS}.disposeTitle`) }}</div>
    <p class="tip">{{ t(`${NS}.disposeTip`) }}</p>
    <div v-if="!info?.disposedAt" class="dispose-actions">
      <el-button v-permission="'task:edit'" type="success" plain size="small" @click="doReturn">
        {{ t(`${NS}.returnBtn`) }}
      </el-button>
      <el-button v-permission="'task:edit'" type="danger" plain size="small" @click="createDestroyDraft">
        {{ t(`${NS}.createDestroyDraft`) }}
      </el-button>
    </div>

    <div v-if="!info?.disposedAt" class="destroy-confirm-box">
      <el-input-number v-model="destroyIdInput" :min="1" :precision="0" :placeholder="t(`${NS}.destroyIdLabel`)" controls-position="right" style="width: 100%" />
      <el-button v-permission="'task:edit'" size="small" type="primary" class="confirm-destroy-btn" @click="confirmByDestroyId">
        {{ t(`${NS}.confirmDestroyBtn`) }}
      </el-button>
    </div>
  </div>
</template>

<style scoped>
.sl-alert {
  margin-bottom: var(--bs-space-3);
}

.sec-title {
  font-weight: 600;
  margin-bottom: var(--bs-space-2);
}

.tip {
  font-size: var(--bs-typography-font-size-xs);
  color: var(--bs-color-fg-muted);
}

.dispose-actions {
  display: flex;
  gap: var(--bs-space-2);
  flex-wrap: wrap;
  margin-bottom: var(--bs-space-3);
}

.confirm-destroy-btn {
  margin-top: var(--bs-space-2);
}
</style>
