import { createLedgerApi } from './ledger'
import { download, request } from './http'
import type { LedgerRow } from './types'

/* ---------------- 数模资产与 CAM（`/digitalasset`） ---------------- */

/** 数模资产版本链（`das_asset_file`） */
export const assetFileApi = createLedgerApi('/digitalasset/asset-files', 'asset-files')
/** CAM 刀路（`das_cam_toolpath`） */
export const camToolpathApi = createLedgerApi('/digitalasset/cam-toolpaths', 'cam-toolpaths')
/** 扫描比对（`das_scan_check`） */
export const scanCheckApi = createLedgerApi('/digitalasset/scan-checks', 'scan-checks')

/**
 * 把数模文件挂到**已建好的草稿版本行**上（`POST /digitalasset/asset-files/upload`）。
 *
 * multipart 表单字段一律 **snake_case**（本仓惯例：只有查询参数走 camelCase）。
 * 只允许挂草稿行 —— 已确认 / 已冻结的版本不允许换文件。
 */
export function uploadAssetFile(file: File, assetId: string, revisionNo: string): Promise<LedgerRow> {
  const form = new FormData()
  form.append('file', file)
  form.append('asset_id', assetId)
  form.append('revision_no', revisionNo)
  return request<LedgerRow>({
    url: '/digitalasset/asset-files/upload',
    method: 'post',
    data: form,
  })
}

/** 下载数模文件（带归属鉴权 + `nosniff`；走 blob，不直连 URL —— 直连不带 Authorization 头） */
export function downloadAssetFile(id: number, fallbackName: string): Promise<void> {
  return download({ url: `/digitalasset/asset-files/${id}/download`, method: 'get' }, fallbackName)
}
