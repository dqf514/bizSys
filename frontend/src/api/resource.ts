import { request, toQuery } from './http'
import { createLedgerApi } from './ledger'
import type {
  ResourceCategoryRow,
  ResourceCheckItemRow,
  ResourceCheckRow,
  ResourceCheckSummary,
  ResourceEventRow,
  ResourceInstrumentRow,
  ResourceRow,
  ResourceScanItemResult,
  ResourceScanSummary,
} from './types'

export interface ResourcePage {
  items: ResourceRow[]
  total: number
  page: number
  size: number
}

export function listResources(params: Record<string, unknown> = {}): Promise<ResourcePage> {
  return request({ url: '/asset/resources', method: 'get', params: toQuery(params) })
}

export function getResourceCounts(): Promise<{
  all: number
  byObjectType: Record<string, number>
  byStatus: Record<string, number>
}> {
  return request({ url: '/asset/resources/counts', method: 'get' })
}

export function getResource(id: number): Promise<ResourceRow & {
  instrumentItems: ResourceInstrumentRow[]
  eventItems: ResourceEventRow[]
}> {
  return request({ url: `/asset/resources/${id}`, method: 'get' })
}

export function updateResource(id: number, payload: Record<string, unknown>): Promise<ResourceRow> {
  return request({ url: `/asset/resources/${id}`, method: 'put', data: payload })
}

export function generateResourceCode(id: number, rebuild = false): Promise<ResourceRow> {
  return request({ url: `/asset/resources/${id}/code`, method: 'post', data: { rebuild } })
}

export function syncResources(): Promise<Record<string, number>> {
  return request({ url: '/asset/resources/sync', method: 'post' })
}

export function backfillResourceCodes(): Promise<{ scanned: number; created: number }> {
  return request({ url: '/asset/resources/backfill-codes', method: 'post' })
}

export function resolveResourceAlias(q: string): Promise<{
  aliasCode: string
  resourceId: number | null
  resourceCode: string
  objectType: string
  source: string
} | null> {
  return request({ url: '/asset/resources/aliases', method: 'get', params: { q } })
}

export function listResourceCategories(q = '', limit = 100): Promise<{ items: ResourceCategoryRow[] }> {
  return request({ url: '/asset/resource-categories', method: 'get', params: { q, limit } })
}

/* ---------------- 标签二维码 / 扫码直达 / 扫码盘点（0.48.0） ---------------- */

/** 资源盘点单（九件套） */
export const resourceCheckApi = createLedgerApi<ResourceCheckRow>('/asset/resource-checks', 'resource-checks')

export function listResourceCheckItems(
  id: number,
  params: { result?: string; q?: string } = {},
): Promise<{ items: ResourceCheckItemRow[]; summary: ResourceCheckSummary }> {
  return request({ url: `/asset/resource-checks/${id}/items`, method: 'get', params })
}

export function scanResourceCheckItem(id: number, code: string): Promise<ResourceScanItemResult> {
  return request({ url: `/asset/resource-checks/${id}/scan`, method: 'post', data: { code } })
}

/** 扫码直达（一物一档摘要，必须登录） */
export function scanResource(code: string): Promise<ResourceScanSummary> {
  return request({ url: `/asset/scan/${encodeURIComponent(code)}`, method: 'get' })
}

/**
 * 资产标签二维码（SVG）。
 *
 * **不能用 `<img src>` 直连**（不带 Authorization 头），必须 blob + `URL.createObjectURL`。
 */
export function getResourceLabelQrBlob(id: number, scale = 6): Promise<Blob> {
  return request<Blob>({
    url: `/asset/resources/${id}/qr`,
    method: 'get',
    params: { scale },
    responseType: 'blob',
  })
}
