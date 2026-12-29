import { request, download, toQuery } from './http'
import type { Attachment, Contract, ContractFinanceSummary, ContractOption, ListQuery, PageResult } from './types'

export function listContracts(params: ListQuery) {
  return request<PageResult<Contract>>({
    url: '/contract/contracts',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function contractCounts() {
  return request<Record<string, number>>({ url: '/contract/contracts/counts', method: 'get' })
}

export function getContract(id: number) {
  return request<Contract>({ url: `/contract/contracts/${id}`, method: 'get' })
}

export function createContract(data: Partial<Contract>) {
  return request<Contract>({ url: '/contract/contracts', method: 'post', data })
}

export function updateContract(id: number, data: Partial<Contract>) {
  return request<Contract>({ url: `/contract/contracts/${id}`, method: 'put', data })
}

export function deleteContract(id: number) {
  return request<void>({ url: `/contract/contracts/${id}`, method: 'delete' })
}

export function submitContract(id: number) {
  return request<void>({ url: `/contract/contracts/${id}/submit`, method: 'post' })
}

export function voidContract(id: number) {
  return request<Contract>({ url: `/contract/contracts/${id}/void`, method: 'post' })
}

export function deleteAttachment(fileId: number | string) {
  return request<void>({ url: `/contract/attachments/${fileId}`, method: 'delete' })
}

export function exportContracts(params: ListQuery) {
  return download(
    {
      url: '/contract/contracts/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'contracts.xlsx',
  )
}

export function contractOptions(q?: string) {
  return request<ContractOption[]>({
    url: '/contract/contracts/options',
    method: 'get',
    params: q ? { q } : {},
  })
}

export interface FrameworkContractOption {
  /** 框架合同号（与 frameworkNo 同值，兼容存量） */
  id: string
  label: string
  sub?: string
  customerId?: number | null
  customerName?: string
}

export function frameworkContractOptions(customerId?: number, q?: string) {
  return request<FrameworkContractOption[]>({
    url: '/contract/contracts/framework-options',
    method: 'get',
    params: { ...(customerId ? { customer_id: customerId } : {}), ...(q ? { q } : {}) },
  })
}

export function getContractFinanceSummary(id: number) {
  return request<ContractFinanceSummary>({
    url: `/contract/contracts/${id}/finance-summary`,
    method: 'get',
  })
}

export function uploadContractAttachment(contractId: number, file: File, category = 'other') {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  return request<Attachment>({
    url: `/contract/contracts/${contractId}/attachments`,
    method: 'post',
    data: form,
  })
}

export function uploadDeliverableAttachment(contractId: number, deliverableId: number, file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<Attachment>({
    url: `/contract/contracts/${contractId}/deliverables/${deliverableId}/attachments`,
    method: 'post',
    data: form,
  })
}

export function downloadAttachment(fileId: number | string, fileName = 'attachment') {
  return download({ url: `/contract/attachments/${fileId}`, method: 'get' }, fileName)
}
