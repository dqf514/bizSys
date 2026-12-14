import { download, request, toQuery } from './http'
import { createLedgerApi } from './ledger'
import type {
  MetrologyActionResult,
  MetrologyAgencyOption,
  MetrologyAgencyRow,
  MetrologyAlertRow,
  MetrologyCalendar,
  MetrologyCertRow,
  MetrologyExemptionRow,
  MetrologyInstrumentOption,
  MetrologyInstrumentRow,
  MetrologyPlanRow,
  MetrologyResourceOption,
  MetrologySummary,
  PageResult,
} from './types'

/** 器具 / 计划 / 机构走通用九件套（`modelcenter/ledger.py`） */
export const instrumentApi = createLedgerApi<MetrologyInstrumentRow>('/asset/metrology/instruments', 'metrology-instruments')
export const planApi = createLedgerApi<MetrologyPlanRow>('/asset/metrology/plans', 'metrology-plans')
export const agencyApi = createLedgerApi<MetrologyAgencyRow>('/asset/metrology/agencies', 'metrology-agencies')

/* ---------------- 选项 ---------------- */

export function getResourceOptions(q: string): Promise<{ items: MetrologyResourceOption[] }> {
  return request({ url: '/asset/resources/options', method: 'get', params: { q } })
}

export function getInstrumentOptions(q: string): Promise<{ items: MetrologyInstrumentOption[] }> {
  return request({ url: '/asset/metrology/instruments/options', method: 'get', params: { q } })
}

export function getAgencyOptions(q: string): Promise<{ items: MetrologyAgencyOption[] }> {
  return request({ url: '/asset/metrology/agencies/options', method: 'get', params: { q } })
}

export interface StrongStandardOption {
  id: number
  categoryCode: string
  categoryName: string
  cycleMonths: number
  legalOrg: string
}

export function getStrongStandardOptions(): Promise<{ items: StrongStandardOption[] }> {
  return request({ url: '/asset/metrology/strong-standards/options', method: 'get' })
}

/* ---------------- 汇总 / 预警 / 豁免 ---------------- */

export function getMetrologySummary(threshold = 30): Promise<MetrologySummary> {
  return request({ url: '/asset/metrology/summary', method: 'get', params: { threshold } })
}

export function getMetrologyAlerts(threshold = 30): Promise<{ items: MetrologyAlertRow[] }> {
  return request({ url: '/asset/metrology/alerts', method: 'get', params: { threshold } })
}

export function sendMetrologyAlerts(payload: {
  threshold?: number
  ids?: number[]
  force?: boolean
}): Promise<MetrologyActionResult> {
  return request({ url: '/asset/metrology/alerts/send', method: 'post', data: payload })
}

export function exportMetrologyAlerts(payload: { threshold?: number; ids?: number[] }): Promise<void> {
  return download({ url: '/asset/metrology/alerts/export', method: 'post', data: payload }, 'metrology-alerts.xlsx')
}

export function getExemptions(activeOnly = true): Promise<{ items: MetrologyExemptionRow[] }> {
  return request({ url: '/asset/metrology/exemptions', method: 'get', params: { activeOnly } })
}

export function createExemption(payload: {
  instrumentId: number
  reason: string
  validFrom?: string
  validTo?: string
  remark?: string
}): Promise<MetrologyExemptionRow> {
  return request({ url: '/asset/metrology/exemptions', method: 'post', data: payload })
}

export function cancelExemption(id: number): Promise<MetrologyExemptionRow> {
  return request({ url: `/asset/metrology/exemptions/${id}/cancel`, method: 'post' })
}

export function enforceMetrologyStop(): Promise<MetrologyActionResult> {
  return request({ url: '/asset/metrology/enforce-stop', method: 'post' })
}

/* ---------------- 计划动作 ---------------- */

export function initiateInstruments(payload: {
  ids: number[]
  ownerId?: number | null
  ownerName?: string
  planDate?: string | null
  planType?: string
}): Promise<MetrologyActionResult> {
  return request({ url: '/asset/metrology/instruments/initiate', method: 'post', data: payload })
}

export function generatePlans(payload: { year: number; includeOverdue?: boolean }): Promise<MetrologyActionResult> {
  return request({ url: '/asset/metrology/plans/generate', method: 'post', data: payload })
}

export function remindPlans(ids: number[] = []): Promise<MetrologyActionResult> {
  return request({ url: '/asset/metrology/plans/remind', method: 'post', data: { ids } })
}

export function getPlanCalendar(year: number, month: number): Promise<MetrologyCalendar> {
  return request({ url: '/asset/metrology/plans/calendar', method: 'get', params: { year, month } })
}

export function assignPlan(id: number, payload: { ownerId?: number | null; ownerName?: string }): Promise<MetrologyPlanRow> {
  return request({ url: `/asset/metrology/plans/${id}/assign`, method: 'put', data: payload })
}

export function sendPlan(
  id: number,
  payload: { agencyCode: string; sentDate?: string | null; expectBackAt?: string | null },
): Promise<MetrologyPlanRow> {
  return request({ url: `/asset/metrology/plans/${id}/send`, method: 'put', data: payload })
}

export function completePlan(
  id: number,
  payload: { doneDate?: string | null; certNo: string; certData?: Record<string, unknown> | null },
): Promise<MetrologyPlanRow> {
  return request({ url: `/asset/metrology/plans/${id}/complete`, method: 'put', data: payload })
}

/* ---------------- 证书库（定制端点） ---------------- */

export function listCerts(params: Record<string, unknown> = {}): Promise<PageResult<MetrologyCertRow>> {
  return request({ url: '/asset/metrology/certificates', method: 'get', params: toQuery(params) })
}

export function getCert(id: number): Promise<MetrologyCertRow> {
  return request({ url: `/asset/metrology/certificates/${id}`, method: 'get' })
}

export function createCert(payload: Record<string, unknown>): Promise<MetrologyCertRow> {
  return request({ url: '/asset/metrology/certificates', method: 'post', data: payload })
}

export function updateCert(id: number, payload: Record<string, unknown>): Promise<MetrologyCertRow> {
  return request({ url: `/asset/metrology/certificates/${id}`, method: 'put', data: payload })
}

export function deleteCert(id: number): Promise<{ id: number; deleted: boolean }> {
  return request({ url: `/asset/metrology/certificates/${id}`, method: 'delete' })
}

export function getCertVersions(certNo: string): Promise<{ items: MetrologyCertRow[] }> {
  return request({ url: '/asset/metrology/certificates/versions', method: 'get', params: { certNo } })
}

export function uploadCertFile(id: number, file: File): Promise<MetrologyCertRow> {
  const form = new FormData()
  form.append('file', file)
  return request({ url: `/asset/metrology/certificates/${id}/file`, method: 'post', data: form })
}

export function downloadCertFile(id: number, fallbackName: string, inline = true): Promise<void> {
  return download(
    { url: `/asset/metrology/certificates/${id}/file`, method: 'get', params: { inline } },
    fallbackName,
  )
}

export interface CertOcrDraft {
  empty: boolean
  reason?: string
  textLength?: number
  textPreview?: string
  certNo?: string
  issueDate?: string
  validTo?: string
  conclusion?: string
  certType?: string
  institution?: string
  fileHash?: string
}

export function ocrCertFile(file: File): Promise<CertOcrDraft> {
  const form = new FormData()
  form.append('file', file)
  return request({ url: '/asset/metrology/certificates/ocr', method: 'post', data: form })
}
