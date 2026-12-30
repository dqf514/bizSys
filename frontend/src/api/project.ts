import { request, download, toQuery } from './http'
import { createLedgerApi } from './ledger'
import type {
  ApplyTemplateStats,
  AutoDocResult,
  ClosureGateStatus,
  ListQuery,
  PageResult,
  ProcessTemplate,
  ProgressRecordResult,
  Project,
  ProjectClosure,
  ProjectCostLedger,
  ProjectCostSummary,
  ProjectGantt,
  ProjectProgressLog,
  ProjectQuote,
  ProjectReview,
  ProjectReviewItem,
  ProjectTask,
  ProjectTaskPayload,
  ProjectWorkspace,
  ProjectTaskChangeLog,
  OpsBoard,
  RateCardItem,
  TransitionItem,
} from './types'

/* ---------- 项目 ---------- */

export function listProjects(params: ListQuery) {
  return request<PageResult<Project>>({
    url: '/project/projects',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function projectCounts() {
  return request<Record<string, number>>({ url: '/project/projects/counts', method: 'get' })
}

export function getProject(id: number) {
  return request<Project & { gantt: ProjectGantt }>({
    url: `/project/projects/${id}`,
    method: 'get',
  })
}

export function createProject(data: Partial<Project>) {
  return request<Project>({ url: '/project/projects', method: 'post', data })
}

/** 基于合同立项（合同须已审批通过） */
export function createProjectFromContract(data: Partial<Project>) {
  return request<Project>({ url: '/project/projects/from-contract', method: 'post', data })
}

export function updateProject(id: number, data: Partial<Project>) {
  return request<Project>({ url: `/project/projects/${id}`, method: 'put', data })
}

export function deleteProject(id: number) {
  return request<void>({ url: `/project/projects/${id}`, method: 'delete' })
}

/** 提交立项审批（F5）：审批通过后进入策划阶段 */
export function submitProject(id: number) {
  return request<Project>({ url: `/project/projects/${id}/submit`, method: 'post' })
}

/* ---------- 项目任务（甘特行）---------- */

export function listProjectTasks(projectId: number) {
  return request<{ items: ProjectTask[]; total: number }>({
    url: `/project/projects/${projectId}/tasks`,
    method: 'get',
  })
}

export function createProjectTask(projectId: number, data: ProjectTaskPayload) {
  return request<ProjectGantt>({
    url: `/project/projects/${projectId}/tasks`,
    method: 'post',
    data,
  })
}

export function updateProjectTask(id: number, data: ProjectTaskPayload) {
  return request<ProjectGantt>({ url: `/project/project-tasks/${id}`, method: 'put', data })
}

export function deleteProjectTask(id: number) {
  return request<void>({ url: `/project/project-tasks/${id}`, method: 'delete' })
}

/** 从任务输入与已发布排期自动生成甘特 */
export function generateProjectTasks(
  projectId: number,
  data: { taskIds?: number[]; groupCode?: string; overwrite?: boolean },
) {
  return request<ProjectGantt>({
    url: `/project/projects/${projectId}/generate-tasks`,
    method: 'post',
    data,
  })
}

export function projectGantt(projectId: number) {
  return request<ProjectGantt>({ url: `/project/projects/${projectId}/gantt`, method: 'get' })
}

export function exportProjects(params: ListQuery) {
  return download(
    {
      url: '/project/projects/export',
      method: 'post',
      // 导出端点按 `request.query_params` 过滤（与列表同一套），所以筛选条件走查询串而不是请求体
      params: toQuery(params as Record<string, unknown>),
    },
    'projects.xlsx',
  )
}

/* ---------- 项目报价（模型中心 0.34.0）---------- */

export function listQuotes(params: ListQuery) {
  return request<PageResult<ProjectQuote>>({
    url: '/project/quotes',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function quoteCounts() {
  return request<Record<string, number>>({ url: '/project/quotes/counts', method: 'get' })
}

export function getQuote(id: number) {
  return request<ProjectQuote>({ url: `/project/quotes/${id}`, method: 'get' })
}

/** 合计由服务端算（请求里的 totalAmount 被忽略） */
export function createQuote(data: Partial<ProjectQuote>) {
  return request<ProjectQuote>({ url: '/project/quotes', method: 'post', data })
}

export function updateQuote(id: number, data: Partial<ProjectQuote>) {
  return request<ProjectQuote>({ url: `/project/quotes/${id}`, method: 'put', data })
}

export function deleteQuote(id: number) {
  return request<void>({ url: `/project/quotes/${id}`, method: 'delete' })
}

/** 当前状态下可走的边（前端 TransitionBar 的数据源） */
export function quoteTransitions(id: number) {
  return request<{ items: TransitionItem[] }>({
    url: `/project/quotes/${id}/transitions`,
    method: 'get',
  })
}

/** 执行一次状态流转；`values` 里放该边 `need` 声明的必填字段 */
export function transitionQuote(id: number, action: string, values: Record<string, unknown> = {}) {
  return request<ProjectQuote>({
    url: `/project/quotes/${id}/transition`,
    method: 'post',
    data: { action, values },
  })
}

/**
 * 提交报价审批（0.35.0：提交边交给审批引擎驱动）。
 *
 * 报价**不允许人工直通**（`pass_through=False`）：未配置启用的流程定义时后端直接报错。
 * 「编制人不得自批」在审批通过钩子里判（违规 99105，整笔审批回滚）。
 */
export function submitQuote(id: number) {
  return request<ProjectQuote>({ url: `/project/quotes/${id}/submit`, method: 'post' })
}

export function exportQuotes(params: ListQuery) {
  return download(
    {
      url: '/project/quotes/export',
      method: 'post',
      params: toQuery(params as Record<string, unknown>),
    },
    'project-quotes.xlsx',
  )
}

/* ---------- 费率卡（目录由工艺模板派生）---------- */

export function listRateCards() {
  return request<{ items: RateCardItem[]; total: number }>({
    url: '/project/rate-cards',
    method: 'get',
  })
}

export function saveRateCards(items: Partial<RateCardItem>[]) {
  return request<{ items: RateCardItem[]; total: number; created: number; updated: number }>({
    url: '/project/rate-cards',
    method: 'put',
    data: { items },
  })
}

/* ---------- 工艺模板 ---------- */

export function listTemplates() {
  return request<{ items: ProcessTemplate[]; total: number }>({
    url: '/project/templates',
    method: 'get',
  })
}

export function getTemplate(code: string) {
  return request<ProcessTemplate>({ url: `/project/templates/${code}`, method: 'get' })
}

export function createTemplate(data: Record<string, unknown>) {
  return request<ProcessTemplate>({ url: '/project/templates', method: 'post', data })
}

export function updateTemplate(code: string, data: Record<string, unknown>) {
  return request<ProcessTemplate>({
    url: `/project/templates/${encodeURIComponent(code)}`,
    method: 'put',
    data,
  })
}

export function copyTemplate(code: string, data: { newCode: string; name?: string }) {
  return request<ProcessTemplate>({
    url: `/project/templates/${encodeURIComponent(code)}/copy`,
    method: 'post',
    data,
  })
}

export function deleteTemplate(code: string, dryRun = false) {
  return request<unknown>({
    url: `/project/templates/${encodeURIComponent(code)}`,
    method: 'delete',
    params: dryRun ? { dry_run: 1 } : undefined,
  })
}

/* ---------- WBS：套用模板 / 自动单据 / 进度（模型中心 0.35.0）---------- */

/**
 * 套用工艺模板：按 `project/gantt.py` 排期生成 / 重排 WBS 行。
 *
 * 已有 WBS 且未传 `replace` 时后端拒绝（99121）—— 不悄悄把现场进度抹掉。
 */
export function applyTemplate(
  projectId: number,
  data: { templateCode: string; replace?: boolean; createTasks?: boolean; ownerId?: number | null; ownerName?: string },
) {
  return request<ProjectGantt & { applied: ApplyTemplateStats }>({
    url: `/project/projects/${projectId}/apply-template`,
    method: 'post',
    data,
  })
}

/**
 * 触发 WBS 行声明的自动单据（工单 / 检验 / 发运）。
 *
 * **幂等**：构造器自带 `exists` 判定，重复触发不会重复建单；未登记构造器的类型返回
 * `pending` 而不报错（批次落地顺序不该让端点 500）。显式 `docTypes` 会**覆盖**每行自己的声明。
 */
export function buildAutodocs(
  projectId: number,
  data: { wbsCodes?: string[]; docTypes?: string[] } = {},
) {
  return request<{ items: AutoDocResult[]; total: number }>({
    url: `/project/projects/${projectId}/autodocs`,
    method: 'post',
    data,
  })
}

/** 录一次 WBS 进度（写进度日志 + 更新甘特行 + 回算项目加权进度） */
export function recordProgress(
  taskId: number,
  data: { progress: number; note?: string; actualDate?: string },
) {
  return request<ProgressRecordResult>({
    url: `/project/project-tasks/${taskId}/progress`,
    method: 'post',
    data,
  })
}

/* ---------- WBS 工序流转（0.51.0）：接收 / 提交 / 回退 ---------- */

/** 接收 / 开工：未开始或待接收 → 进行中 */
export function acceptTask(taskId: number) {
  return request<{ id: number; status: string }>({
    url: `/project/project-tasks/${taskId}/accept`,
    method: 'post',
  })
}

/** 提交完工：进行中 → 完成（前置必须全部完成，且必须填报工时） */
export function submitTask(
  taskId: number,
  data: { manHours: number; cncHours: number; note?: string; workDate?: string },
) {
  return request<{ id: number; status: string; progress: number; actualManHours: number; actualCncHours: number }>({
    url: `/project/project-tasks/${taskId}/submit`,
    method: 'post',
    data,
  })
}

/** 回退：本行回未开始、上一道回进行中（两边进度归零，必须填原因） */
export function rollbackTask(taskId: number, reason: string) {
  return request<{ id: number; status: string; prev: { id: number; wbsCode: string; name: string; status: string } }>(
    {
      url: `/project/project-tasks/${taskId}/rollback`,
      method: 'post',
      data: { reason },
    },
  )
}

export function progressLogs(taskId: number) {
  return request<{ items: ProjectProgressLog[]; total: number }>({
    url: `/project/project-tasks/${taskId}/progress-logs`,
    method: 'get',
  })
}

/** WBS 工序更新履历（0.55.0） */
export function taskChangeLogs(taskId: number) {
  return request<{ items: ProjectTaskChangeLog[]; total: number }>({
    url: `/project/project-tasks/${taskId}/change-logs`,
    method: 'get',
  })
}

/** 更新工序建议工时（工时日报展示；管理员 / 项目经理可改） */
export function updateSuggestedHours(
  taskId: number,
  data: { suggestedManHours: number; suggestedCncHours: number },
) {
  return request<{ id: number; suggestedManHours: number; suggestedCncHours: number }>({
    url: `/project/project-tasks/${taskId}/suggested-hours`,
    method: 'put',
    data,
  })
}

/* ---------- 模型中心·项目中心（0.51.0） ---------- */

/** 项目工作台概览（合同引用 / 闭环状态 / 今日进度 / 当前工序 / 里程碑） */
export function getProjectWorkspace(projectId: number) {
  return request<ProjectWorkspace>({ url: `/project/center/workspace/${projectId}`, method: 'get' })
}

/** 运营看板（工序视角） */
export function getOpsBoard() {
  return request<OpsBoard>({ url: '/project/center/board', method: 'get' })
}

/* ---------- 项目评审 ---------- */

export function listReviews(params: ListQuery) {
  return request<PageResult<ProjectReview>>({
    url: '/project/reviews',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function reviewCounts() {
  return request<Record<string, number>>({ url: '/project/reviews/counts', method: 'get' })
}

export function getReview(id: number) {
  return request<ProjectReview>({ url: `/project/reviews/${id}`, method: 'get' })
}

export function createReview(data: Partial<ProjectReview>) {
  return request<ProjectReview>({ url: '/project/reviews', method: 'post', data })
}

export function updateReview(id: number, data: Partial<ProjectReview>) {
  return request<ProjectReview>({ url: `/project/reviews/${id}`, method: 'put', data })
}

export function deleteReview(id: number) {
  return request<void>({ url: `/project/reviews/${id}`, method: 'delete' })
}

export function uploadReviewAttachment(file: File) {
  const form = new FormData()
  form.append('file', file)
  return request<{ id: number; name: string; url: string; size: number; contentType?: string }>({
    url: '/project/review-attachments/upload',
    method: 'post',
    data: form,
  })
}

export function deleteReviewAttachment(aid: number) {
  return request<unknown>({ url: `/project/review-attachments/${aid}`, method: 'delete' })
}

export function downloadReviewAttachment(aid: number, fileName: string) {
  return download({ url: `/project/review-attachments/${aid}/download`, method: 'get' }, fileName)
}

export function reviewTransitions(id: number) {
  return request<{ items: TransitionItem[] }>({
    url: `/project/reviews/${id}/transitions`,
    method: 'get',
  })
}

export function transitionReview(id: number, action: string, values: Record<string, unknown> = {}) {
  return request<ProjectReview>({
    url: `/project/reviews/${id}/transition`,
    method: 'post',
    data: { action, values },
  })
}

/* ---------- 评审意见 ---------- */

export function createReviewItem(reviewId: number, data: Partial<ProjectReviewItem>) {
  return request<ProjectReviewItem>({
    url: `/project/reviews/${reviewId}/items`,
    method: 'post',
    data,
  })
}

export function updateReviewItem(id: number, data: Partial<ProjectReviewItem>) {
  return request<ProjectReviewItem>({ url: `/project/review-items/${id}`, method: 'put', data })
}

export function deleteReviewItem(id: number) {
  return request<void>({ url: `/project/review-items/${id}`, method: 'delete' })
}

/** 关闭意见（**必须填关闭证据** —— 这是评审闭环的判定依据） */
export function closeReviewItem(id: number, closeEvidence: string) {
  return request<ProjectReviewItem>({
    url: `/project/review-items/${id}/close`,
    method: 'post',
    data: { closeEvidence },
  })
}

/** 重新打开意见（关闭错了 / 整改不到位；评审轮次已关闭时不允许） */
export function reopenReviewItem(id: number) {
  return request<ProjectReviewItem>({ url: `/project/review-items/${id}/reopen`, method: 'post' })
}

/* ---------- 成本归集台账 ---------- */

export function listCosts(params: ListQuery) {
  return request<PageResult<ProjectCostLedger>>({
    url: '/project/costs',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

/** 项目成本汇总（`baseline` = 报价基线，`actual` = 其余来源；成本永不与结算单合并） */
export function costSummary(projectId: number) {
  return request<ProjectCostSummary>({
    url: '/project/costs/summary',
    method: 'get',
    params: { projectId },
  })
}

export function getCost(id: number) {
  return request<ProjectCostLedger>({ url: `/project/costs/${id}`, method: 'get' })
}

/** 人工录入一条成本（`sourceType` 固定 `manual`） */
export function createCost(data: Partial<ProjectCostLedger>) {
  return request<ProjectCostLedger>({ url: '/project/costs', method: 'post', data })
}

export function updateCost(id: number, data: Partial<ProjectCostLedger>) {
  return request<ProjectCostLedger>({ url: `/project/costs/${id}`, method: 'put', data })
}

/** 工单成本行核价（FB202612160007）：仅 `sourceType='work_order'` 行可核价，金额 ≥ 0 */
export function priceCost(id: number, data: { amount: number; note?: string; version?: number }) {
  return request<ProjectCostLedger>({ url: `/project/costs/${id}/price`, method: 'post', data })
}

export function deleteCost(id: number) {
  return request<void>({ url: `/project/costs/${id}`, method: 'delete' })
}

export function exportCosts(params: ListQuery) {
  return download(
    {
      url: '/project/costs/export',
      method: 'post',
      params: toQuery(params as Record<string, unknown>),
    },
    'project-costs.xlsx',
  )
}

/* ---------- 项目结项 ---------- */

export function listClosures(params: ListQuery) {
  return request<PageResult<ProjectClosure>>({
    url: '/project/closures',
    method: 'get',
    params: toQuery(params as Record<string, unknown>),
  })
}

export function closureCounts() {
  return request<Record<string, number>>({ url: '/project/closures/counts', method: 'get' })
}

/** 结项门禁现状（只读；未注册的门禁不出现在出参里） */
export function closureGates(projectId: number) {
  return request<ClosureGateStatus>({
    url: '/project/closures/gates',
    method: 'get',
    params: { projectId },
  })
}

export function getClosure(id: number) {
  return request<ProjectClosure>({ url: `/project/closures/${id}`, method: 'get' })
}

export function createClosure(data: Partial<ProjectClosure>) {
  return request<ProjectClosure>({ url: '/project/closures', method: 'post', data })
}

export function updateClosure(id: number, data: Partial<ProjectClosure>) {
  return request<ProjectClosure>({ url: `/project/closures/${id}`, method: 'put', data })
}

export function deleteClosure(id: number) {
  return request<void>({ url: `/project/closures/${id}`, method: 'delete' })
}

/** 提交结项审批：先过门禁（未通过 99119），再发起流程（`pass_through=False`，不允许人工直通） */
export function submitClosure(id: number) {
  return request<ProjectClosure>({ url: `/project/closures/${id}/submit`, method: 'post' })
}

/** 当前可走的边（结项三条边全部 engine-bound，这里恒为空列表 —— 保留端点只为口径一致） */
export function closureTransitions(id: number) {
  return request<{ items: TransitionItem[] }>({
    url: `/project/closures/${id}/transitions`,
    method: 'get',
  })
}

/** 人工流转入口 —— 结项三条边都由审批引擎驱动，调用必然报 67007 */
export function transitionClosure(id: number, action: string, values: Record<string, unknown> = {}) {
  return request<ProjectClosure>({
    url: `/project/closures/${id}/transition`,
    method: 'post',
    data: { action, values },
  })
}

/* ---------- 项目发运（模型中心 0.38.0） ---------- */

/**
 * 发运单台账（`prj_shipment`）—— 九件套客户端。
 *
 * 状态机 `pending → shipped → signed` / `void` **不接审批引擎**，人工流转即可；
 * 结项门禁 `shipment_signed` 读这张表。
 */
export const shipmentApi = createLedgerApi('/project/shipments', 'shipments')

/* ---------------- 发运运单段/轨迹/关联（G-10，0.109.0） ---------------- */

export function getShipmentLegs(id: number) {
  return request<{ items: Record<string, unknown>[] }>({ url: `/project/shipments/${id}/legs`, method: 'get' })
}

export function addShipmentLeg(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/project/shipments/${id}/legs`, method: 'post', data })
}

export function setShipmentLegStatus(id: number, legId: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({
    url: `/project/shipments/${id}/legs/${legId}/status`,
    method: 'post',
    data,
  })
}

export function getShipmentEvents(id: number) {
  return request<{ items: Record<string, unknown>[] }>({ url: `/project/shipments/${id}/events`, method: 'get' })
}

export function addShipmentEvent(id: number, data: Record<string, unknown>) {
  return request<Record<string, unknown>>({ url: `/project/shipments/${id}/events`, method: 'post', data })
}

export function getShipmentRelations(id: number) {
  return request<{
    freights: Record<string, unknown>[]
    sampleHandovers: Record<string, unknown>[]
    prototypeLoans: Record<string, unknown>[]
  }>({ url: `/project/shipments/${id}/relations`, method: 'get' })
}

export function linkShipmentFreight(id: number, freightId: number) {
  return request<{ ok: boolean }>({
    url: `/project/shipments/${id}/freights/link`,
    method: 'post',
    data: { freightId },
  })
}
