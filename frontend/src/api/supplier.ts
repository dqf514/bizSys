import { download, request, toQuery } from './http'

export interface SupplierOverviewRow {
  id: number
  customerNo: string
  name: string
  taxNo: string
  admitStatus: string
  cooperationStatus: string
  admitStage: string
  riskLevel: string
  lifecycleState: string
}

export function listSupplierOverview(params: Record<string, unknown> = {}) {
  return request<{ items: SupplierOverviewRow[]; total: number; lifecycleCounts: Record<string, number> }>({
    url: '/crm/suppliers/overview',
    method: 'get',
    params: toQuery(params),
  })
}

export function changeSupplierStatus(id: number, action: string, reason: string) {
  return request<SupplierOverviewRow>({
    url: `/crm/suppliers/customers/${id}/status`,
    method: 'post',
    data: { action, reason },
  })
}

export function listSupplierCerts(params: Record<string, unknown> = {}) {
  return request<{ items: Record<string, unknown>[]; total: number }>({
    url: '/crm/suppliers/certs',
    method: 'get',
    params: toQuery(params),
  })
}

export function createSupplierCert(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/crm/suppliers/certs', method: 'post', data })
}

export function updateSupplierCert(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/certs/${id}`, method: 'put', data })
}

export function verifySupplierCert(id: number, data: { verifyResult: string; verifyUrl?: string; verifyNote: string }) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/certs/${id}/verify`, method: 'post', data })
}

export function uploadSupplierCertFile(id: number, file: File) {
  const fd = new FormData()
  fd.append('file', file)
  return request<Record<string, unknown>>({
    url: `/crm/suppliers/certs/${id}/attachment`,
    method: 'post',
    data: fd,
    headers: { 'Content-Type': 'multipart/form-data' },
  })
}

export function listSupplierCertAttachments(id: number) {
  return request<{ items: { id: number; name: string; size: number; url: string }[] }>({
    url: `/crm/suppliers/certs/${id}/attachments`,
    method: 'get',
  })
}

export function downloadSupplierCertAttachment(certId: number, attId: number, name: string) {
  return download(
    { url: `/crm/suppliers/certs/${certId}/attachment/${attId}/download`, method: 'get' },
    name || 'attachment',
  )
}

export function scanSupplierCerts() {
  return request<{ due: number; expired: number; autoFrozen: number }>({
    url: '/crm/suppliers/certs/scan-due',
    method: 'post',
    data: {},
  })
}

export function listSupplierSnapshots(params: Record<string, unknown> = {}) {
  return request<{ items: Record<string, unknown>[]; total: number }>({
    url: '/crm/suppliers/snapshots',
    method: 'get',
    params: toQuery(params),
  })
}

export function publishSupplierSnapshot(reason: string) {
  return request<Record<string, unknown>>({
    url: '/crm/suppliers/snapshots/publish',
    method: 'post',
    data: { reason },
  })
}

export function getSupplierSnapshot(id: number) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/snapshots/${id}`, method: 'get' })
}

export function listSupplierAuditTemplates() {
  return request<{ items: Record<string, unknown>[] }>({ url: '/crm/suppliers/audit-templates', method: 'get' })
}

export function saveSupplierAuditTemplate(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/crm/suppliers/audit-templates', method: 'post', data })
}

export function exportSupplierAuditTemplates() {
  return download(
    { url: '/crm/suppliers/audit-templates/export', method: 'get' },
    'supplier-audit-templates.json',
  )
}

export function importSupplierAuditTemplates(data: Record<string, unknown>) {
  return request<{ imported: number }>({ url: '/crm/suppliers/audit-templates/import', method: 'post', data })
}

export function listSupplierAudits(params: Record<string, unknown> = {}) {
  return request<{ items: Record<string, unknown>[]; total: number }>({
    url: '/crm/suppliers/audits',
    method: 'get',
    params: toQuery(params),
  })
}

export function supplierAuditCounts() {
  return request<Record<string, number>>({ url: '/crm/suppliers/audits/counts', method: 'get' })
}

export function createSupplierAudit(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/crm/suppliers/audits', method: 'post', data })
}

export function getSupplierAudit(id: number) {
  return request<{
    audit: Record<string, unknown>
    items: Record<string, unknown>[]
    capasDetail: Record<string, unknown>[]
    quality: { ncrs: Record<string, unknown>[]; capas: Record<string, unknown>[] }
  }>({ url: `/crm/suppliers/audits/${id}`, method: 'get' })
}

export function saveSupplierAuditScores(id: number, items: Record<string, unknown>[]) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/audits/${id}/scores`, method: 'post', data: { items } })
}

export function updateSupplierAudit(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/audits/${id}`, method: 'put', data })
}

export function submitSupplierAudit(id: number) {
  return request<Record<string, unknown>>({ url: `/crm/suppliers/audits/${id}/submit`, method: 'post' })
}

export function generateSupplierAuditNcrs(id: number) {
  return request<Record<string, unknown>>({
    url: `/crm/suppliers/audits/${id}/ncrs`,
    method: 'post',
    data: { createCapa: true },
  })
}

export function listSupplierScorecards(params: Record<string, unknown> = {}) {
  return request<{ items: Record<string, unknown>[]; total: number }>({
    url: '/crm/suppliers/scorecards',
    method: 'get',
    params: toQuery(params),
  })
}

export function upsertSupplierScorecard(data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: '/crm/suppliers/scorecards', method: 'post', data })
}
