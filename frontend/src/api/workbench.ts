import { request, toQuery } from './http'
import type { ListQuery, MyWork, NotifyCounts, NotifyItem, PageResult } from './types'

/** list current user's in-app notifications (`status=unread` filters unread only) */
export function listNotifies(params: ListQuery) {
  return request<PageResult<NotifyItem>>({
    url: '/admin/notifies',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

/** message-center tab counts: all / unread / per business type */
export function getNotifyCounts() {
  return request<NotifyCounts>({ url: '/admin/notifies/counts', method: 'get' })
}

export function notifyUnreadCount() {
  return request<{ count: number }>({ url: '/admin/notifies/unread-count', method: 'get' })
}

export function markNotifyRead(id: number) {
  return request<void>({ url: `/admin/notifies/${id}/read`, method: 'post' })
}

export function markAllNotifiesRead() {
  return request<void>({ url: '/admin/notifies/read-all', method: 'post' })
}

/**
 * 我今天要做的（N4 / 0.43.0）：审批待办 / 我负责的任务 / 指派给我的工单 / 待我处理的检验。
 *
 * **仅登录即可** —— 无权限的段服务端直接不返回，前端不需要再按权限裁剪；
 * 每行带 `link`，点击直接跳具体单据（审批 `?instanceId=`、台账 `?id=`）。
 */
export function getMyWork() {
  return request<MyWork>({ url: '/workbench/my-work', method: 'get' })
}

export interface OpsMetrics {
  center: string
  centerLabel: string
  bizBlock: string
  taskInProgress: number
  taskDraft: number
  taskOverdue: number
  contractApproving: number
  openOpsItems: number
  materialShortageItems: number
  kittingShortage: number
  toolLoanOverdue: number
  runningApprovals: number
}

export function getOpsMetrics(center = '') {
  return request<OpsMetrics>({
    url: '/workbench/ops-metrics',
    method: 'get',
    params: { center: center || undefined },
  })
}
