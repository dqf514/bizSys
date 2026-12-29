import { request, download, toQuery } from './http'
import type {
  Customer,
  CustomerAccount,
  CustomerDetail,
  CustomerOption,
  ListQuery,
  PageResult,
  PartnerAccount,
  PartnerAttachment,
  PartnerContact,
  PartnerProcurement,
  PartnerStaff,
} from './types'

export function listCustomers(params: ListQuery) {
  return request<PageResult<Customer>>({
    url: '/crm/customers',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function customerCounts() {
  return request<Record<string, number>>({ url: '/crm/customers/counts', method: 'get' })
}

export function getCustomer(id: number) {
  return request<CustomerDetail>({ url: `/crm/customers/${id}`, method: 'get' })
}

export function createCustomer(data: Partial<Customer>) {
  return request<Customer>({ url: '/crm/customers', method: 'post', data })
}

export function updateCustomer(id: number, data: Partial<Customer>) {
  return request<Customer>({ url: `/crm/customers/${id}`, method: 'put', data })
}

export function deleteCustomer(id: number) {
  return request<void>({ url: `/crm/customers/${id}`, method: 'delete' })
}

export function exportCustomers(params: ListQuery) {
  return download(
    {
      url: '/crm/customers/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'customers.xlsx',
  )
}

export function downloadCustomerTemplate() {
  return download({ url: '/crm/customers/template', method: 'get' }, 'customer-template.xlsx')
}

export function importCustomers(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<void>({ url: '/crm/customers/import', method: 'post', data: form })
}

export function customerOptions(q: string, limit = 20, partnerType = '') {
  return request<CustomerOption[]>({
    url: '/crm/customers/options',
    method: 'get',
    params: { q, limit, partner_type: partnerType || undefined },
  })
}

/* ---------- 联系人 ---------- */

export function listPartnerContacts(customerId: number) {
  return request<{ items: PartnerContact[]; total: number }>({
    url: `/crm/customers/${customerId}/contacts`,
    method: 'get',
  })
}

export function createPartnerContact(customerId: number, data: Partial<PartnerContact>) {
  return request<PartnerContact>({
    url: `/crm/customers/${customerId}/contacts`,
    method: 'post',
    data,
  })
}

export function updatePartnerContact(id: number, data: Partial<PartnerContact>) {
  return request<PartnerContact>({ url: `/crm/contacts/${id}`, method: 'put', data })
}

export function deletePartnerContact(id: number) {
  return request<void>({ url: `/crm/contacts/${id}`, method: 'delete' })
}

/* ---------- 附件 ---------- */

export function listPartnerAttachments(customerId: number, category = '') {
  return request<{ items: PartnerAttachment[]; total: number }>({
    url: `/crm/customers/${customerId}/attachments`,
    method: 'get',
    params: { category: category || undefined },
  })
}

export function uploadPartnerAttachment(
  customerId: number,
  file: File,
  category: string,
  remark = '',
) {
  const form = new FormData()
  form.append('file', file)
  form.append('category', category)
  form.append('remark', remark)
  return request<PartnerAttachment>({
    url: `/crm/customers/${customerId}/attachments`,
    method: 'post',
    data: form,
  })
}

export function downloadPartnerAttachment(id: number, fileName = 'attachment') {
  return download({ url: `/crm/attachments/${id}`, method: 'get' }, fileName)
}

export function deletePartnerAttachment(id: number) {
  return request<void>({ url: `/crm/attachments/${id}`, method: 'delete' })
}

/* ---------- 供应商采购清单 ---------- */

export function customerProcurement(customerId: number) {
  return request<PartnerProcurement>({
    url: `/crm/customers/${customerId}/procurement`,
    method: 'get',
  })
}

/* ---------- 门户账号（列表统一走 /crm/accounts；供应商账号的写操作仍在 /procurement/partners） ---------- */

/**
 * `partner_user` 同时装供应商投标账号与客户自助账号，**列表端点唯一**：`GET /crm/accounts`，
 * 服务端默认只返回 `customer`。供应商账号视图必须显式传 `'supplier'`，
 * 往来单位详情抽屉的「门户账号」页签要跨类型看绑定账号，传 `'all'`。
 */
export type PartnerAccountType = 'supplier' | 'customer' | 'all'

export function listPartnerAccounts(
  params: ListQuery,
  accountType: PartnerAccountType = 'supplier',
) {
  return request<PageResult<PartnerAccount>>({
    url: '/crm/accounts',
    method: 'get',
    params: toQuery({ ...(params as Record<string, unknown>), accountType }),
  })
}

export function partnerAccountCounts(accountType: PartnerAccountType = 'supplier') {
  return request<Record<string, number>>({
    url: '/crm/accounts/counts',
    method: 'get',
    params: { accountType },
  })
}

export function reviewPartnerAccount(
  id: number,
  data: { approve: boolean; comment?: string; customerId?: number | null },
) {
  return request<PartnerAccount>({
    url: `/procurement/partners/${id}/review`,
    method: 'post',
    data,
  })
}

export interface PartnerAccountPayload {
  username?: string
  password?: string
  companyName: string
  contactName?: string
  phone?: string
  email?: string
  /** 编辑时始终显式发送：number=改绑，null=解绑；新建时可省略 */
  customerId?: number | null
  permScope?: string
}

export function createPartnerAccount(
  data: PartnerAccountPayload & { username: string; password: string },
) {
  return request<PartnerAccount>({ url: '/procurement/partners', method: 'post', data })
}

export function updatePartnerAccount(id: number, data: PartnerAccountPayload) {
  return request<PartnerAccount>({ url: `/procurement/partners/${id}`, method: 'put', data })
}

export function resetPartnerAccountPassword(id: number, password?: string) {
  return request<{ id: number; username: string; password: string }>({
    url: `/procurement/partners/${id}/password`,
    method: 'post',
    data: { password: password || undefined },
  })
}

export function deletePartnerAccount(id: number) {
  return request<null>({ url: `/procurement/partners/${id}`, method: 'delete' })
}

/* ---------- B2 客户自助体系：客户方人员备案 + 客户自助账号 ---------- */

export function listPartnerStaffs(params: ListQuery) {
  return request<PageResult<PartnerStaff>>({
    url: '/crm/partner-staffs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function partnerStaffCounts() {
  return request<Record<string, number>>({ url: '/crm/partner-staffs/counts', method: 'get' })
}

export function getPartnerStaff(id: number) {
  return request<PartnerStaff>({ url: `/crm/partner-staffs/${id}`, method: 'get' })
}

/** 内部代登记客户方人员（客户电话/邮件提供的信息补录） */
export function createPartnerStaff(data: Partial<PartnerStaff>) {
  return request<PartnerStaff>({ url: '/crm/partner-staffs', method: 'post', data })
}

/** 审核备案：approve 时可勾选访客系统权限并指定业务负责人 */
export function reviewPartnerStaff(
  id: number,
  data: {
    action: 'approve' | 'reject'
    comment?: string
    bizOwnerId?: number | null
    bizOwnerName?: string
    visitPerm?: string | null
    ndaSigned?: boolean | null
  },
) {
  return request<PartnerStaff>({ url: `/crm/partner-staffs/${id}/review`, method: 'post', data })
}

export function togglePartnerStaff(id: number, status: 'approved' | 'disabled') {
  return request<PartnerStaff>({
    url: `/crm/partner-staffs/${id}/toggle`,
    method: 'post',
    params: { status },
  })
}

export function exportPartnerStaffs(params: ListQuery) {
  return download(
    {
      url: '/crm/partner-staffs/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
    },
    'partner-staffs.xlsx',
  )
}

export function listCustomerAccounts(params: ListQuery) {
  return request<PageResult<CustomerAccount>>({
    url: '/crm/accounts',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function customerAccountCounts() {
  return request<Record<string, number>>({ url: '/crm/accounts/counts', method: 'get' })
}

/** 账号审核：approve 时绑定往来单位 + 客户经理 + 权限范围 + 人员名额 */
export function reviewCustomerAccount(
  id: number,
  data: {
    action: 'approve' | 'reject'
    comment?: string
    customerId?: number | null
    managerId?: number | null
    managerName?: string
    permScope?: string | null
    staffLimit?: number | null
  },
) {
  return request<CustomerAccount>({ url: `/crm/accounts/${id}/review`, method: 'post', data })
}

export function toggleCustomerAccount(id: number, status: 'enabled' | 'disabled') {
  return request<CustomerAccount>({
    url: `/crm/accounts/${id}/toggle`,
    method: 'post',
    params: { status },
  })
}
