import { request, toQuery } from './http'
import type {
  McBiCost,
  McBiSummary,
  McDuplicates,
  McFlow,
  McLifecycleView,
  McOrphans,
  McPing,
  McQcSummary,
  McQualityView,
  McRecalcResult,
  McResourceCostView,
  McScanLogRow,
  McScanResult,
  PageResult,
} from './types'

/* ---------------- 模型中心平台层（`/modelcenter`，0.39.0） ----------------
 *
 * 跨域**只读**聚合 + 两个动作（重算成本 / 触发扫描）。
 * 全部端点都没有 `/{id}` 路径参数，所以不存在「静态路径被路径参数吃掉」的顺序坑。
 */

/* ---------------- 平台自检（仅登录） ---------------- */

/** 平台自检：状态机 / 状态词表是否装配 */
export function getPlatformPing(): Promise<McPing> {
  return request<McPing>({ url: '/modelcenter/ping', method: 'get' })
}

/** 已注册状态机清单（诊断用，不含业务数据） */
export function getPlatformFlows(): Promise<McFlow[]> {
  return request<McFlow[]>({ url: '/modelcenter/flows', method: 'get' })
}

/* ---------------- BI ---------------- */

/** 全站 KPI 总览（项目 / 工单 / 质量 / 资产 / 交付 / 成本 / 扫描） */
export function getBiSummary(): Promise<McBiSummary> {
  return request<McBiSummary>({ url: '/modelcenter/bi/summary', method: 'get' })
}

/**
 * 项目成本归集看板（不传 `projectId` = 全部项目，最多 200 行）。
 *
 * 口径文案由服务端下发（`caliber` / `caliberEn`），前端不写死。
 */
export function getBiCost(projectId?: number): Promise<McBiCost> {
  return request<McBiCost>({
    url: '/modelcenter/bi/cost',
    method: 'get',
    params: toQuery({ projectId }),
  })
}

/**
 * 幂等重算成本归集行（工单完工占位行 / 外协验收行 / 已批准报价基线）。
 *
 * **不改人工结果**：工单占位行只补缺失、外协行金额以单据为准、报价基线只补缺失。
 * 权限 `project:cost:recalc`（不是 BI 权限）。
 */
export function recalcCost(projectId?: number): Promise<McRecalcResult> {
  return request<McRecalcResult>({
    url: '/modelcenter/bi/cost/recalc',
    method: 'post',
    data: { projectId: projectId ?? null },
  })
}

/* ---------------- 看板视图 ---------------- */

/** 项目全生命周期：WBS 进度 / 评审闭环 / 成本基线 vs 实际 / 发运 / 结项 / 门禁 */
export function getProjectLifecycle(projectId?: number, limit?: number): Promise<McLifecycleView> {
  return request<McLifecycleView>({
    url: '/modelcenter/views/project-lifecycle',
    method: 'get',
    params: toQuery({ projectId, limit }),
  })
}

/** 质量体系看板：检验合格率、NCR 分布、CAPA 逾期、内审发现、KPI、受控文件 */
export function getQualityView(): Promise<McQualityView> {
  return request<McQualityView>({ url: '/modelcenter/views/quality', method: 'get' })
}

/** 资源与成本看板：成本按类型 / 来源 + 保养成本 + 转台工时 + 能耗 */
export function getResourceCostView(): Promise<McResourceCostView> {
  return request<McResourceCostView>({ url: '/modelcenter/views/resource-cost', method: 'get' })
}

/* ---------------- 数据质量 ---------------- */

/** 数据质量总览：扫描留痕累计 + 当前风险 + 悬空引用 / 重复行计数 */
export function getQcSummary(): Promise<McQcSummary> {
  return request<McQcSummary>({ url: '/modelcenter/qc/summary', method: 'get' })
}

/**
 * 悬空软引用样本（**只读诊断，不清洗**）。
 *
 * 置空可能等于放宽权限（`hr_authorization.scope_device_id`），所以只找出来给管理员看。
 * `checks` 恒为全部检查项，`code` 只过滤 `items`；白名单外的 `code` 按「全部」处理。
 */
export function getQcOrphans(code?: string, limit?: number): Promise<McOrphans> {
  return request<McOrphans>({
    url: '/modelcenter/qc/orphans',
    method: 'get',
    params: toQuery({ code, limit }),
  })
}

/** 同键多行分组（**只读诊断，不合并、不删除**） */
export function getQcDuplicates(code?: string, limit?: number): Promise<McDuplicates> {
  return request<McDuplicates>({
    url: '/modelcenter/qc/duplicates',
    method: 'get',
    params: toQuery({ code, limit }),
  })
}

/**
 * 扫描发现留痕（`mc_scan_log`，**只追加**：本表没有任何改删端点）。
 *
 * 支持 `q` / `filters[kind]` / `filters[severity]` / `range[due_date]` / `sort`，
 * 与其它列表同一套 `apply_list_filters` 协议。
 */
export function listScanLog(params: Record<string, unknown> = {}): Promise<PageResult<McScanLogRow>> {
  return request<PageResult<McScanLogRow>>({
    url: '/modelcenter/qc/scan-log',
    method: 'get',
    params: toQuery(params),
  })
}

/**
 * 手动触发一次扫描（幂等：同一 `(kind, ref_no, due_date)` 不会写两行）。
 *
 * `kinds` 留空 = 全部六类；白名单外的值被静默忽略。
 * 权限 `modelcenter:qc:scan`。
 */
export function runScan(kinds: string[] = []): Promise<McScanResult> {
  return request<McScanResult>({
    url: '/modelcenter/qc/scan',
    method: 'post',
    data: { kinds },
  })
}
