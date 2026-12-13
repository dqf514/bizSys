import { createLedgerApi } from './ledger'
import { request } from './http'
import type { LedgerRow } from './types'

/* ---------------- EHS（`/ehs`） ---------------- */

/** 环境监测记录（`ehs_env_record`；监测点位是物理标识，**不发号**） */
export const envRecordApi = createLedgerApi('/ehs/env-records', 'env-records')
/** 烘箱记录（`ehs_oven_record`） */
export const ovenRecordApi = createLedgerApi('/ehs/oven-records', 'oven-records')
/** 危化品台账（`ehs_chemical`；低库存是读时 `statusHint`，不落库） */
export const chemicalApi = createLedgerApi('/ehs/chemicals', 'chemicals')
/** 废弃物记录（`ehs_waste_record`） */
export const wasteRecordApi = createLedgerApi('/ehs/waste-records', 'waste-records')
/** 能耗记录（`ehs_energy_record`） */
export const energyRecordApi = createLedgerApi('/ehs/energy-records', 'energy-records')
/** 数据与样件销毁单（`ehs_destroy_record`） */
export const destroyRecordApi = createLedgerApi('/ehs/destroy-records', 'destroy-records')

/**
 * 提交销毁单审批（`POST /ehs/destroy-records/{id}/submit`）。
 *
 * 销毁是**不可逆**动作，口径最严：绑定 `pass_through=False`（未配置启用的流程定义时
 * 提交直接报错，不允许人工直通）；提交 / 批准 / 驳回三条边是 engine-bound ——
 * 人工 `POST …/transition` 一律 `67007`，只能走这个端点。
 * 出参 = 销毁单行 + `flowInstanceId`。
 */
export function submitDestroyRecord(id: number): Promise<LedgerRow> {
  return request<LedgerRow>({
    url: `/ehs/destroy-records/${id}/submit`,
    method: 'post',
  })
}
