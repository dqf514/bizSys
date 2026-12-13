import { createLedgerApi } from './ledger'
import { request } from './http'
import type { LedgerRow } from './types'

/* ---------------- 质量体系（`/quality`） ---------------- */

/** 检验单（`qms_inspection`，含来料 IQC） */
export const inspectionApi = createLedgerApi('/quality/inspections', 'inspections')
/** 受控文件（`qms_controlled_doc`） */
export const controlledDocApi = createLedgerApi('/quality/controlled-docs', 'controlled-docs')
/** 不合格品 NCR（`qms_nonconformity`） */
export const nonconformityApi = createLedgerApi('/quality/nonconformities', 'nonconformities')
/** 纠正预防措施 CAPA（`qms_capa`，8D） */
export const capaApi = createLedgerApi('/quality/capas', 'capas')
/** 内部审核（`qms_internal_audit`） */
export const internalAuditApi = createLedgerApi('/quality/internal-audits', 'internal-audits')
/** 质量 KPI（`qms_kpi`） */
export const qualityKpiApi = createLedgerApi('/quality/kpis', 'kpis')

/**
 * 提交受控文件审批（`POST /quality/controlled-docs/{id}/submit`）。
 *
 * **不允许人工直通**：未配置启用的流程定义直接报错。提交 / 批准 / 驳回三条边是
 * engine-bound —— 人工 `POST …/transition` 会被 `67007` 拒，只能走这个端点。
 * 出参 = 受控文件行 + `flowInstanceId`。
 */
export function submitControlledDoc(id: number): Promise<LedgerRow> {
  return request<LedgerRow>({
    url: `/quality/controlled-docs/${id}/submit`,
    method: 'post',
  })
}
