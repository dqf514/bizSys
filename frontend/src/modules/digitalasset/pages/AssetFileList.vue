<script setup lang="ts">
/**
 * 数模资产版本链（`das_asset_file`）。
 *
 * 版本行与文件是两步：先建草稿行（资产码 + 版本号），再把数模文件挂上去 ——
 * 上传 / 下载作为行内额外动作，文件大小 / 校验和 / 文件名由后端回填（新建时隐藏、其余态只读）。
 */
import { computed, reactive, ref } from 'vue'
import LedgerPage from '@/components/ledger/LedgerPage.vue'
import AssetFileUpload from '@/modules/digitalasset/components/AssetFileUpload.vue'
import { useLedgerOptions } from '@/components/ledger/options'
import { useRowBusy } from '@/composables/useRowBusy'
import { assetFileApi, downloadAssetFile } from '@/api/digitalasset'
import type { ListColumn } from '@/components/list/types'
import type { SearchField } from '@/components/list/SearchBar.vue'
import type { ActionItem } from '@/components/list/ActionBar.vue'
import type { LedgerRow } from '@/api/types'

defineOptions({ name: 'AssetFileList' })

const NS = 'digitalasset.assetFile'
const { opts } = useLedgerOptions(NS)
const busy = useRowBusy()

const ledgerRef = ref<InstanceType<typeof LedgerPage> | null>(null)

const columns: ListColumn[] = [
  { prop: 'assetId', minWidth: 150, showOverflowTooltip: true },
  { prop: 'revisionNo', width: 100 },
  { prop: 'projectNo', minWidth: 140, showOverflowTooltip: true },
  { prop: 'sourceFormat', width: 110 },
  { prop: 'fileName', minWidth: 180, showOverflowTooltip: true },
  { prop: 'fileSizeMb', width: 110, align: 'right' },
  { prop: 'updateTime', labelKey: 'common.form.updateTime', width: 160, sortable: 'update_time' },
]

const searchFields = computed<SearchField[]>(() => [
  { key: 'project_no', labelKey: `${NS}.field.project_no`, width: 180 },
  { key: 'asset_id', labelKey: `${NS}.field.asset_id`, width: 180 },
  {
    key: 'source_format',
    labelKey: `${NS}.field.source_format`,
    type: 'select',
    options: opts('source_format'),
    width: 160,
  },
])

const upload = reactive({ visible: false, assetId: '', revisionNo: '' })

function extraRowActions(row: LedgerRow): ActionItem[] {
  const actions: ActionItem[] = []
  if (row.fileName) {
    actions.push({
      key: 'download',
      tip: 'common.action.download',
      perm: 'digitalasset:assetFile:export',
      loading: busy.isBusy(`dl-${row.id}`),
    })
  }
  if (String(row.status) === 'draft') {
    actions.push({ key: 'upload', tip: 'common.action.upload', perm: 'digitalasset:assetFile:edit' })
  }
  return actions
}

async function onExtraAction(key: string, row: LedgerRow) {
  if (key === 'download') {
    try {
      await busy.run(`dl-${row.id}`, () => downloadAssetFile(row.id, String(row.fileName)))
    } catch {
      /* http 已提示 */
    }
    return
  }
  if (key === 'upload') {
    upload.assetId = String(row.assetId ?? '')
    upload.revisionNo = String(row.revisionNo ?? '')
    upload.visible = true
  }
}

function onUploaded() {
  ledgerRef.value?.refresh()
}
</script>

<template>
  <LedgerPage
    ref="ledgerRef"
    :ns="NS"
    :api="assetFileApi"
    perm-prefix="digitalasset:assetFile"
    :columns="columns"
    :search-fields="searchFields"
    :locked-states="['frozen', 'void']"
    doc-no-prop="assetId"
    related-kind="das_asset_file"
    :system-fields="['file_path', 'file_name', 'file_size_mb', 'checksum_sha256']"
    :extra-row-actions="extraRowActions"
    :extra-action-handler="onExtraAction"
  />

  <AssetFileUpload
    v-model="upload.visible"
    :asset-id="upload.assetId"
    :revision-no="upload.revisionNo"
    @success="onUploaded"
  />
</template>
