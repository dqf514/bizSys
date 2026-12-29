import { request, toQuery } from './http'

export interface MaterialReqItem {
  id?: number
  itemId: number
  itemCode?: string
  itemName?: string
  spec?: string
  unit?: string
  reqQty: number
  issuedQty?: number
  purpose?: string
}

export interface MaterialReq {
  id: number
  reqNo: string
  taskId?: number | null
  taskNo: string
  projectId?: number | null
  projectNo: string
  planId?: number | null
  center: string
  applicantId?: number | null
  applicantName: string
  deptId?: number | null
  deptName: string
  warehouseId?: number | null
  warehouseName: string
  warehouse: string
  sourceType: string
  sourceId?: number | null
  status: string
  statusText: string
  flowInstanceId?: number | null
  remark: string
  version: number
  createTime: string
  updateTime: string
  items?: MaterialReqItem[]
}

export interface MaterialReqPayload {
  taskId?: number | null
  projectId?: number | null
  planId?: number | null
  center?: string
  warehouseId?: number | null
  warehouseName?: string
  warehouse?: string
  sourceType?: string
  sourceId?: number | null
  remark?: string
  items: MaterialReqItem[]
  version?: number
}

export function listMaterialReqs(params: Record<string, unknown> = {}) {
  return request<{ items: MaterialReq[]; total: number; page: number; size: number }>({
    url: '/asset/material-reqs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function materialReqCounts() {
  return request<Record<string, number>>({ url: '/asset/material-reqs/counts', method: 'get' })
}

export function getMaterialReq(id: number) {
  return request<MaterialReq>({ url: `/asset/material-reqs/${id}`, method: 'get' })
}

export function createMaterialReq(data: MaterialReqPayload) {
  return request<MaterialReq>({ url: '/asset/material-reqs', method: 'post', data })
}

export function updateMaterialReq(id: number, data: MaterialReqPayload) {
  return request<MaterialReq>({ url: `/asset/material-reqs/${id}`, method: 'put', data })
}

export function deleteMaterialReq(id: number) {
  return request({ url: `/asset/material-reqs/${id}`, method: 'delete' })
}

export function submitMaterialReq(id: number) {
  return request<MaterialReq>({ url: `/asset/material-reqs/${id}/submit`, method: 'post' })
}

export function cancelMaterialReq(id: number) {
  return request<MaterialReq>({ url: `/asset/material-reqs/${id}/cancel`, method: 'post' })
}

export function createMaterialReqOutbound(id: number) {
  return request<{ stockOrderId: number; orderNo: string; created: boolean }>({
    url: `/asset/material-reqs/${id}/create-outbound`,
    method: 'post',
  })
}

export function materialReqToPurchase(id: number) {
  return request<{ requestId: number; requestNo: string; created: boolean }>({
    url: `/asset/material-reqs/${id}/to-purchase-request`,
    method: 'post',
  })
}
