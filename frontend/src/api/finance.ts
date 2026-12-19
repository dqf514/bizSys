import { request, download, toQuery } from './http'
import type {
  InvoiceDetail,
  InvoiceListItem,
  ListQuery,
  PageResult,
  Payment,
  PaymentDetail,
  Settlement,
  SettlementDetail,
  SettlementTaskOption,
} from './types'

export interface CreateSettlementPayload {
  taskId: number
  /** 0.28.0：可省略 —— 省略时由「合同可开票余额」推导；填了则差额记入调整留痕 */
  amount?: number
  invoiceableAmount?: number
  adjustReason?: string
  remark?: string
}

export interface AdjustSettlementPayload {
  /** 绝对值与增量二选一 */
  amount?: number
  delta?: number
  invoiceableAmount?: number
  reason: string
}

export interface UpdateInvoicePayload {
  invoiceNo: string
  amount: number
  taxRate?: number | null
  buyerName?: string
  sellerName?: string
  invoiceDate?: string
}

export interface CreatePaymentPayload {
  settlementId: number
  payType: string
  payerName: string
  payerAccount?: string
  amount: number
  bank?: string
  paidAt: string
  remark?: string
}

export function listSettlements(params: ListQuery) {
  return request<PageResult<Settlement>>({
    url: '/finance/settlements',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function settlementCounts() {
  return request<Record<string, number>>({ url: '/finance/settlements/counts', method: 'get' })
}

export function settlementTaskOptions(q?: string) {
  return request<SettlementTaskOption[]>({
    url: '/finance/settlements/task-options',
    method: 'get',
    params: q ? { q } : {},
  })
}

export function createSettlement(data: CreateSettlementPayload) {
  return request<Settlement>({ url: '/finance/settlements', method: 'post', data })
}

export function getSettlement(id: number) {
  return request<SettlementDetail>({ url: `/finance/settlements/${id}`, method: 'get' })
}

export function applyInvoice(id: number) {
  return request<void>({ url: `/finance/settlements/${id}/apply-invoice`, method: 'post' })
}

export function sendSettlementConfirm(id: number, data: { receiverId: number; note?: string }) {
  return request<Settlement>({ url: `/finance/settlements/${id}/send-confirm`, method: 'post', data })
}

export function confirmSettlement(id: number, data: { action: 'confirm' | 'object'; note?: string }) {
  return request<Settlement>({ url: `/finance/settlements/${id}/confirm`, method: 'post', data })
}

export function submitSettlement(id: number) {
  return request<void>({ url: `/finance/settlements/${id}/submit`, method: 'post' })
}

/** 0.28.0 结算金额调整（留痕） */
export function adjustSettlement(id: number, data: AdjustSettlementPayload) {
  return request<Settlement>({ url: `/finance/settlements/${id}/adjust`, method: 'post', data })
}

export function updateInvoice(id: number, data: UpdateInvoicePayload) {
  return request<SettlementDetail>({ url: `/finance/invoices/${id}`, method: 'put', data })
}

export function listInvoices(params: ListQuery) {
  return request<PageResult<InvoiceListItem>>({
    url: '/finance/invoices',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function invoiceCounts() {
  return request<Record<string, number>>({ url: '/finance/invoices/counts', method: 'get' })
}

/** 发票详情（0.75.0 列表查看统一）：行数据 + 关联结算单摘要 */
export function getInvoice(id: number) {
  return request<InvoiceDetail>({ url: `/finance/invoices/${id}`, method: 'get' })
}

export function exportInvoices(params: ListQuery) {
  return download(
    {
      url: '/finance/invoices/export',
      method: 'get',
      params: toQuery(params as Record<string, unknown>),
    },
    'invoices.xlsx',
  )
}

export function listPayments(params: ListQuery) {
  return request<PageResult<Payment>>({
    url: '/finance/payments',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function createPayment(data: CreatePaymentPayload) {
  return request<Payment>({ url: '/finance/payments', method: 'post', data })
}

export function paymentCounts() {
  return request<Record<string, number>>({ url: '/finance/payments/counts', method: 'get' })
}

/** 到账详情（0.75.0 列表查看统一）：行数据 + 关联结算单摘要 */
export function getPayment(id: number) {
  return request<PaymentDetail>({ url: `/finance/payments/${id}`, method: 'get' })
}

/** 提交回款复核（F5）：复核通过后才计入结算单已到账金额 */
export function submitPayment(id: number) {
  return request<Payment>({ url: `/finance/payments/${id}/submit`, method: 'post' })
}

export function exportSettlements(params: ListQuery) {
  return download(
    {
      url: '/finance/settlements/export',
      method: 'get',
      params: toQuery(params as Record<string, unknown>),
    },
    'settlements.xlsx',
  )
}

export function exportPayments(params: ListQuery) {
  return download(
    {
      url: '/finance/payments/export',
      method: 'get',
      params: toQuery(params as Record<string, unknown>),
    },
    'payments.xlsx',
  )
}
