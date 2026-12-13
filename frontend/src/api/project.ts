import { request, download, toQuery } from './http'
import type {
  ListQuery,
  PageResult,
  ProcessTemplate,
  Project,
  ProjectGantt,
  ProjectQuote,
  ProjectTask,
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

export function createProjectTask(projectId: number, data: Partial<ProjectTask>) {
  return request<ProjectGantt>({
    url: `/project/projects/${projectId}/tasks`,
    method: 'post',
    data,
  })
}

export function updateProjectTask(id: number, data: Partial<ProjectTask>) {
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
      data: toQuery(params as Record<string, unknown>),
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

export function exportQuotes(params: ListQuery) {
  return download(
    {
      url: '/project/quotes/export',
      method: 'post',
      data: toQuery(params as Record<string, unknown>),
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
