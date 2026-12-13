import { createLedgerApi } from './ledger'
import { request } from './http'
import type { LedgerRow } from './types'

/* ---------------- MES 执行（`/mes`） ---------------- */

/** 油泥批次（`mes_clay_batch`） */
export const clayBatchApi = createLedgerApi('/mes/clay-batches', 'clay-batches')
/** 油泥材料（`mes_clay_material`） */
export const clayMaterialApi = createLedgerApi('/mes/clay-materials', 'clay-materials')
/** 加工工单（`mes_work_order`） */
export const workOrderApi = createLedgerApi('/mes/work-orders', 'work-orders')
/** 工程变更（`mes_change_request`） */
export const changeRequestApi = createLedgerApi('/mes/change-requests', 'change-requests')
/** 增材制造（`mes_am_job`） */
export const amJobApi = createLedgerApi('/mes/am-jobs', 'am-jobs')
/** 涂装（`mes_coat_job`） */
export const coatJobApi = createLedgerApi('/mes/coat-jobs', 'coat-jobs')
/** 齐套检查（`mes_kitting`） */
export const kittingApi = createLedgerApi('/mes/kittings', 'kittings')
/** 外协（`mes_outsourcing`） */
export const outsourcingApi = createLedgerApi('/mes/outsourcings', 'outsourcings')

/**
 * 提交工程变更审批（`POST /mes/change-requests/{id}/submit`）。
 *
 * **不允许人工直通**：未配置启用的流程定义直接报错。提交 / 批准 / 驳回三条边是
 * engine-bound —— 人工 `POST …/transition` 会被 `67007` 拒，只能走这个端点。
 * 出参 = 变更单行 + `flowInstanceId`。
 */
export function submitChangeRequest(id: number): Promise<LedgerRow> {
  return request<LedgerRow>({
    url: `/mes/change-requests/${id}/submit`,
    method: 'post',
  })
}
