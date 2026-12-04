<script setup lang="ts">
/**
 * 设备台账表单弹窗（B6）：设备新增 / 编辑。
 *
 * 从 `asset/pages/EquipmentList.vue` 抽出。表单状态与保存逻辑归本组件，
 * 父组件只负责显隐（`v-model:visible`）、传入待编辑行（`row`，`null` = 新增）
 * 以及在 `saved` 之后刷新台账列表与设备下拉。
 */
import { computed, reactive, ref, watch } from 'vue'
import { ElMessage, type FormInstance } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { createEquipment, updateEquipment } from '@/api/asset'
import type { Equipment } from '@/api/asset'
import { useDeptTree, useSupplierOptions } from '../composables/useAssetOptions'

defineOptions({ name: 'EquipmentFormDialog' })

const props = defineProps<{
  visible: boolean
  row: Equipment | null
  statusOptions: { value: string; label: string }[]
  categoryOptions: { value: string; label: string }[]
}>()

const emit = defineEmits<{
  (e: 'update:visible', v: boolean): void
  (e: 'saved'): void
}>()

const { t } = useI18n()
const deptTree = useDeptTree()
const suppliers = useSupplierOptions()

const visible = computed({
  get: () => props.visible,
  set: (v: boolean) => emit('update:visible', v),
})

const editingId = computed(() => props.row?.id ?? null)

const formRef = ref<FormInstance>()
const formSaving = ref(false)

const form = reactive({
  equipmentNo: '',
  name: '',
  category: 'other',
  model: '',
  spec: '',
  workshop: '',
  location: '',
  vendorId: null as number | null,
  purchaseDate: '',
  commissionDate: '',
  originalValue: 0,
  status: 'idle',
  ownerName: '',
  deptId: null as number | null,
  maintainCycleDays: 0,
  lastMaintainDate: '',
  nextMaintainDate: '',
  runHours: 0,
  remark: '',
  version: null as number | null,
})

function resetForm() {
  Object.assign(form, {
    equipmentNo: '',
    name: '',
    category: 'other',
    model: '',
    spec: '',
    workshop: '',
    location: '',
    vendorId: null,
    purchaseDate: '',
    commissionDate: '',
    originalValue: 0,
    status: 'idle',
    ownerName: '',
    deptId: null,
    maintainCycleDays: 0,
    lastMaintainDate: '',
    nextMaintainDate: '',
    runHours: 0,
    remark: '',
    version: null,
  })
}

function fillForm(row: Equipment) {
  Object.assign(form, {
    equipmentNo: row.equipmentNo,
    name: row.name,
    category: row.category,
    model: row.model,
    spec: row.spec,
    workshop: row.workshop,
    location: row.location,
    vendorId: row.vendorId ?? null,
    purchaseDate: row.purchaseDate ?? '',
    commissionDate: row.commissionDate ?? '',
    originalValue: row.originalValue ?? 0,
    status: row.status,
    ownerName: row.ownerName,
    deptId: row.deptId ?? null,
    maintainCycleDays: row.maintainCycleDays,
    lastMaintainDate: row.lastMaintainDate ?? '',
    nextMaintainDate: row.nextMaintainDate ?? '',
    runHours: row.runHours ?? 0,
    remark: row.remark,
    version: row.version ?? null,
  })
}

/** 打开时（父组件同时置 `row` 与 `visible`）重置 / 回填，与原页面内联逻辑同序 */
watch(
  () => props.visible,
  (v) => {
    if (!v) return
    if (props.row) fillForm(props.row)
    else resetForm()
  },
)

async function saveForm() {
  if (!formRef.value) return
  const ok = await formRef.value.validate().catch(() => false)
  if (!ok) return
  formSaving.value = true
  try {
    if (editingId.value) await updateEquipment(editingId.value, { ...form })
    else await createEquipment({ ...form })
    ElMessage.success(t('common.message.saveSuccess'))
    emit('update:visible', false)
    emit('saved')
  } catch {
    /* http 层已提示 */
  } finally {
    formSaving.value = false
  }
}
</script>

<template>
  <el-dialog
    v-model="visible"
    :title="editingId ? t('asset.equipment.edit') : t('asset.equipment.create')"
    width="var(--bs-layout-dialog-lg)"
    append-to-body
  >
    <el-form ref="formRef" :model="form" label-width="120px">
      <el-row :gutter="12">
        <el-col :span="8">
          <el-form-item
            :label="t('asset.equipment.equipmentNo')"
            prop="equipmentNo"
            :rules="[{ required: true, message: t('common.form.required') }]"
          >
            <el-input v-model="form.equipmentNo" :maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item
            :label="t('asset.equipment.name')"
            prop="name"
            :rules="[{ required: true, message: t('common.form.required') }]"
          >
            <el-input v-model="form.name" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.category')">
            <el-select v-model="form.category" style="width: 100%">
              <el-option
                v-for="o in props.categoryOptions"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.model')">
            <el-input v-model="form.model" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.spec')">
            <el-input v-model="form.spec" :maxlength="255" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.workshop')">
            <el-input v-model="form.workshop" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.location')">
            <el-input v-model="form.location" :maxlength="128" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.vendor')">
            <el-select
              v-model="form.vendorId"
              filterable
              remote
              clearable
              :remote-method="(q: string) => suppliers.search(q)"
              :loading="suppliers.loading.value"
              style="width: 100%"
            >
              <el-option
                v-for="o in suppliers.opts.value"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.dept')">
            <el-tree-select
              v-model="form.deptId"
              :data="deptTree.deptTree.value"
              :props="{ label: 'name', value: 'id', children: 'children' }"
              check-strictly
              clearable
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.owner')">
            <el-input v-model="form.ownerName" :maxlength="64" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.purchaseDate')">
            <el-date-picker
              v-model="form.purchaseDate"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.commissionDate')">
            <el-date-picker
              v-model="form.commissionDate"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.originalValue')">
            <el-input-number
              v-model="form.originalValue"
              :min="0"
              :precision="2"
              :controls="false"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.status')">
            <el-select v-model="form.status" style="width: 100%">
              <el-option
                v-for="o in props.statusOptions"
                :key="o.value"
                :label="o.label"
                :value="o.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.maintainCycleDays')">
            <el-input-number
              v-model="form.maintainCycleDays"
              :min="0"
              :max="3650"
              :controls="false"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.lastMaintainDate')">
            <el-date-picker
              v-model="form.lastMaintainDate"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.nextMaintainDate')">
            <el-date-picker
              v-model="form.nextMaintainDate"
              type="date"
              value-format="YYYY-MM-DD"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="t('asset.equipment.runHours')">
            <el-input-number
              v-model="form.runHours"
              :min="0"
              :precision="2"
              :controls="false"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="t('asset.equipment.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" :maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="visible = false">{{ t('common.action.cancel') }}</el-button>
      <el-button type="primary" :loading="formSaving" @click="saveForm">
        {{ t('common.action.save') }}
      </el-button>
    </template>
  </el-dialog>
</template>
