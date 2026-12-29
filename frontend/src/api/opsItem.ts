import { request, toQuery } from './http'

export interface OpsItem {
  id: number
  itemNo: string
  itemType: string
  itemTypeLabel: string
  bizType: string
  bizId?: number | null
  bizNo: string
  title: string
  content: string
  priority: string
  status: string
  statusLabel: string
  assigneeId?: number | null
  assigneeName: string
  deptId?: number | null
  center: string
  dueAt: string
  resolvedAt: string
  closedAt: string
  resolution: string
  link: string
  version: number
  createTime: string
}

export function listOpsItems(params: Record<string, unknown> = {}) {
  const { viewScope, ...rest } = params
  return request<{ items: OpsItem[]; total: number; page: number; size: number }>({
    url: '/ops-items',
    method: 'get',
    params: toQuery({ ...rest, viewScope: viewScope || undefined } as Record<string, unknown>),
  })
}

export function getOpsItemCounts(viewScope = 'mine') {
  return request<Record<string, number>>({
    url: '/ops-items/counts',
    method: 'get',
    params: { viewScope },
  })
}

export function operateOpsItem(
  id: number,
  data: { action: string; resolution?: string; assigneeId?: number | null; assigneeName?: string },
) {
  return request<OpsItem>({ url: `/ops-items/${id}/action`, method: 'post', data })
}
