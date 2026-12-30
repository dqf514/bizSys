/** Shared API types aligned with docs/api-contract.md */

export interface Envelope<T> {
  code: number
  message: string
  data: T
  traceId?: string
}

export interface PageResult<T> {
  items: T[]
  total: number
  page: number
  size: number
}

/**
 * 错误码注册表 —— **必须与 `backend/app/core/response.py` 逐条镜像，后端是权威**。
 *
 * 约定（此前只有 CLAUDE.md 的口头要求、零强制，现已由
 * `backend/scripts/check_error_code_mirror.py` 机械校验）：
 *
 * 1. **后端新增 / 改名 / 删除任何错误码，必须在同一提交里同步本对象** —— 常量名与数值
 *    都要一致；该脚本按「名字 + 数值」双向比对，漏一个、错一个都会让 CI 失败。
 * 2. 值的分段：0 成功；1xxxx 通用；2xxxx 认证；3xxxx 系统管理；4xxxx CRM；5xxxx 合同；
 *    6xxxx 任务/报告；7xxxx 审批；62xxx OA；63xxx HR；64xxx 销售；65xxx AI；66xxx 反馈；8xxxx 财务；
 *    9xxxx 集成；94xxx 知识库；95xxx 采购；96xxx 招投标/门户；97xxx 资产与库存；
 *    98xxx 访客与安全；99xxx 生产排程/项目。
 * 3. 每条上方的 `//` 注释是后端 `DEFAULT_MESSAGES` 的默认文案，**仅供阅读**，不要在前端
 *    当界面文案用（界面文案一律走 i18n）。
 * 4. `OK`（0）不登记在这里 —— 它不是错误码。
 *
 * 用法：`import { ERR } from '@/api/types'`，然后 `code === ERR.AUTH_UNAUTHORIZED`。
 */
export const ERR = {

  /* ---------- 1xxx 通用 ---------- */
  // 参数校验失败
  GENERIC_PARAM: 10001,
  // 资源不存在
  GENERIC_NOT_FOUND: 10002,
  // 数据已被他人修改，请刷新后重试
  GENERIC_OPTIMISTIC_LOCK: 10003,
  // 系统错误
  GENERIC_SYSTEM: 10005,

  /* ---------- 2xxx 认证授权 ---------- */
  // 未登录或登录已过期
  AUTH_UNAUTHORIZED: 20001,
  // 无权限
  AUTH_FORBIDDEN: 20002,
  // 账号已锁定，请稍后再试
  AUTH_LOCKED: 20003,
  // 原密码错误
  AUTH_OLD_PASSWORD_WRONG: 20004,
  // 企微账号未绑定本地用户
  AUTH_WECOM_NOT_BOUND: 20005,
  // 扫码登录 state 无效或已过期
  AUTH_WECOM_STATE_INVALID: 20006,
  // 需要二次身份验证
  AUTH_STEP_UP_REQUIRED: 20007,
  // 邮箱已被其他账号使用
  AUTH_EMAIL_EXISTS: 20008,
  // 验证码错误或已过期
  AUTH_CAPTCHA_INVALID: 20009,
  // 登录验证状态已失效，请重新登录
  AUTH_MFA_TOKEN_INVALID: 20010,
  // 验证码错误或已失效
  AUTH_MFA_CODE_INVALID: 20011,
  // 该验证通道不可用
  AUTH_MFA_CHANNEL_UNAVAILABLE: 20012,
  // 发送过于频繁，请稍后再试
  AUTH_MFA_SEND_TOO_OFTEN: 20013,
  // 请先绑定手机号或邮箱后再开启二步验证
  AUTH_MFA_NO_CHANNEL_BOUND: 20014,
  // 请求过于频繁，请稍后再试
  AUTH_RATE_LIMITED: 20015,
  // 邮箱验证码登录未启用，请联系管理员
  AUTH_EMAIL_LOGIN_DISABLED: 20016,
  // 该邮箱域名不在允许范围内
  AUTH_EMAIL_DOMAIN_NOT_ALLOWED: 20017,
  // 验证码错误或已失效
  AUTH_EMAIL_CODE_INVALID: 20018,
  // 该邮箱关联多个账号，请联系管理员处理
  AUTH_EMAIL_AMBIGUOUS: 20019,
  // 该邮箱尚未开通账号，请联系管理员
  AUTH_EMAIL_NOT_REGISTERED: 20020,
  // API Key 无效、已停用或已过期
  API_KEY_INVALID: 20021,
  // API Key 调用频率超限
  API_KEY_RATE_LIMITED: 20022,
  // SSO 联合认证（bizSys → MeetingRoom）
  SSO_MEETINGROOM_DISABLED: 20023,
  SSO_TICKET_INVALID: 20024,
  SSO_VERIFY_UNAUTHORIZED: 20025,
  SSO_ACCOUNT_DISABLED: 20026,

  /* ---------- 3xxx 系统管理（审计 / 回收站） ---------- */
  // 用户名已存在
  ADMIN_USERNAME_EXISTS: 30001,
  // 编号规则冲突
  ADMIN_NUMBER_CONFLICT: 30002,
  // 审计链校验不通过：日志可能被篡改或删除
  ADMIN_AUDIT_CHAIN_BROKEN: 30003,
  // 审计链写入锁冲突，请稍后重试
  ADMIN_AUDIT_CHAIN_LOCK_TIMEOUT: 30004,
  // 审计写入失败，操作已回滚
  ADMIN_AUDIT_WRITE_FAILED: 30005,
  // 该记录处于保留期内，暂不能彻底删除
  RECYCLE_RETENTION_ACTIVE: 30006,
  // 回收站记录不存在
  RECYCLE_ENTRY_NOT_FOUND: 30007,
  // 恢复失败，记录已被物理删除或数据表已变更
  RECYCLE_RESTORE_FAILED: 30008,
  // 该记录不在回收站中
  RECYCLE_NOT_RECYLED: 30009,
  // 该记录仍被合规留痕/审计表引用，禁止彻底删除
  RECYCLE_PURGE_BLOCKED: 30010,
  // 邮箱确认码错误或已失效
  MAINTENANCE_PURGE_CODE_INVALID: 30011,
  // 当前管理员未登记邮箱，无法发送确认码
  MAINTENANCE_PURGE_EMAIL_MISSING: 30012,
  // 偏好设置不合法：键名或取值超长
  ADMIN_PREF_INVALID: 30013,
  // 导航预设不合法：页面不存在、数量超限或角色编码过长
  ADMIN_NAV_PRESET_INVALID: 30014,
  // 回收站保留期只允许 30 / 90 / 180 天
  RECYCLE_SETTING_INVALID: 30015,
  // API Key 配置不合法
  ADMIN_API_KEY_INVALID: 30016,
  // API Key 不存在
  ADMIN_API_KEY_NOT_FOUND: 30017,
  // 部门编码已存在
  ADMIN_DEPT_CODE_EXISTS: 30018,

  /* ---------- 4xxx CRM ---------- */
  // 纳税识别码已存在
  CRM_TAX_NO_DUPLICATE: 40001,
  // 当前人员备案状态不允许该操作
  CRM_STAFF_INVALID_STATE: 40002,
  // 客户人员档案不存在
  CRM_STAFF_NOT_FOUND: 40003,
  // 客户自助账号不存在
  CRM_ACCOUNT_NOT_FOUND: 40004,
  // 当前账号状态不允许该操作
  CRM_ACCOUNT_INVALID_STATE: 40005,
  // 账号未绑定往来单位，无法提交委托
  CRM_ACCOUNT_NOT_BOUND: 40006,

  /* ---------- 5xxx 合同 ---------- */
  // 当前合同状态不允许该操作
  CONTRACT_INVALID_STATE: 50001,
  // 审批中合同禁止编辑
  CONTRACT_EDITING_LOCKED: 50002,

  /* ---------- 6xxx 任务 / 报告 / 工序 ---------- */
  // 当前任务状态不允许该操作
  TASK_INVALID_STATE: 60001,
  // 合同未审批通过，不能创建任务
  TASK_CONTRACT_NOT_APPROVED: 60002,
  // 存在未完成签章的报告，任务不能结束
  TASK_REPORT_UNFINISHED: 60003,
  // 当前委托单状态不允许该操作
  TASK_ENTRUST_INVALID_STATE: 60010,
  // 委托单不存在
  TASK_ENTRUST_NOT_FOUND: 60011,
  // 关联合同未审批通过或不属于该客户，不能生成任务
  TASK_ENTRUST_CONTRACT_INVALID: 60012,
  // 该条目已存在报告
  REPORT_EXISTS: 61001,
  // 当前报告状态不允许该操作
  REPORT_INVALID_STATE: 61002,
  // 报告已签章锁定，不能原地修改；请作废后重做
  REPORT_SEALED_LOCKED: 61003,
  // 报告签章签名或内容哈希校验失败
  REPORT_SIGNATURE_INVALID: 61004,
  // 报告含分包但同意书或分包验收未完成，禁止签章
  REPORT_SUBCONTRACT_GATE: 61005,

  /* ---------- 7xxx 审批 ---------- */
  // 无待办
  APPROVAL_NO_TODO: 70001,
  // 非当前审批人
  APPROVAL_NOT_ASSIGNEE: 70002,
  // 审批意见必填
  APPROVAL_COMMENT_REQUIRED: 70003,
  // 已存在进行中的审批实例
  APPROVAL_INSTANCE_RUNNING: 70004,
  // 当前审批状态不允许该操作
  APPROVAL_INVALID_STATE: 70005,
  // 该审批流程已停用
  APPROVAL_FLOW_DISABLED: 70006,
  // 审批节点无可用审批人，流程已阻断（fail-closed）
  APPROVAL_NO_APPROVER: 70007,

  /* ---------- 62xxx OA ---------- */
  // 表单未发布或已停用
  OA_FORM_NOT_PUBLISHED: 62001,
  // 表单定义非法
  OA_SCHEMA_INVALID: 62002,
  // 表单数据校验失败
  OA_DATA_INVALID: 62003,
  // 表单标识+版本已存在
  OA_FORM_CONFLICT: 62004,
  // 当前 OA 单据状态不允许该操作
  OA_INVALID_STATE: 62005,
  // 当前作业申请状态不允许该操作
  OA_WORK_APPLY_INVALID_STATE: 62006,
  // 作业申请单不存在
  OA_WORK_APPLY_NOT_FOUND: 62007,

  /* ---------- 63xxx HR ---------- */
  // 同一日期同一任务已填报，可直接编辑原记录
  HR_TIMESHEET_EXISTS: 63001,
  // 当前工时状态不允许该操作
  HR_TIMESHEET_INVALID_STATE: 63002,
  // 任务不可填报（需为进行中且已关联合同）
  HR_TASK_NOT_FILLABLE: 63003,
  // 不允许填报未来日期
  HR_FUTURE_DATE: 63004,
  // 当前授权状态不允许该操作
  HR_AUTH_INVALID_STATE: 63005,
  // 授权记录不存在
  HR_AUTH_NOT_FOUND: 63006,
  // 您没有完成该操作所需的授权
  HR_AUTH_DENIED: 63007,
  // 职责分离冲突：编制、复核、批准不得由同一人承担
  HR_AUTH_SOD_VIOLATION: 63008,
  // 授权已过期
  HR_AUTH_EXPIRED: 63009,
  // 当前组织/岗位状态不允许该操作
  HR_ORG_INVALID_STATE: 63010,
  // 员工档案不存在
  HR_EMP_NOT_FOUND: 63011,
  // 当前员工档案状态不允许该操作
  HR_EMP_INVALID_STATE: 63012,
  // 工号或证件号已存在
  HR_EMP_DUPLICATE: 63013,
  // 当前人事事务状态不允许该操作
  HR_EMPLOYMENT_INVALID_STATE: 63014,
  // 人事事务单据不存在
  HR_EMPLOYMENT_NOT_FOUND: 63015,
  // 存在雇佣冲突（兼职冲突 / 黑名单限制）
  HR_EMP_CONFLICT: 63016,
  // 岗位不存在
  HR_POSITION_NOT_FOUND: 63017,
  // 当前代理配置状态不允许该操作
  HR_DELEGATE_INVALID_STATE: 63018,
  // 账号已绑定员工档案：姓名/部门/手机/邮箱/工号/入职日期由 HR 档案维护，账号侧只读
  HR_ACCOUNT_DERIVED: 63019,
  HR_AUTH_DEVICE_NOT_FOUND: 63020,

  /* ---------- 64xxx 销售 ---------- */
  // 当前报价单状态不允许该操作
  SALES_QUOTE_INVALID_STATE: 64001,
  // 报价模板未发布或已停用
  SALES_TEMPLATE_NOT_PUBLISHED: 64002,
  // 模板标识+版本已存在
  SALES_TEMPLATE_CONFLICT: 64003,
  // 该报价单已转合同
  SALES_QUOTE_ALREADY_CONVERTED: 64004,
  // 当前营收统计口径不允许该操作
  SALES_REVENUE_INVALID_STATE: 64005,

  /* ---------- 65xxx AI 中心 ---------- */
  // AI 未启用或未配置，请联系管理员
  AI_NOT_CONFIGURED: 65001,
  // 该 AI 功能已被管理员停用
  AI_FEATURE_DISABLED: 65002,
  // AI 调用配额已用完，请明日再试或联系管理员
  AI_QUOTA_EXCEEDED: 65003,
  // AI 无法解析该文件内容
  AI_PARSE_FAILED: 65004,

  /* ---------- 8xxx 财务 ---------- */
  // 当前财务单据状态不允许该操作
  FINANCE_INVALID_STATE: 80001,
  // 该任务已存在结算单
  FINANCE_SETTLEMENT_EXISTS: 80002,
  // 仅任务创建人可发起结算
  FINANCE_NOT_TASK_CREATOR: 80003,
  // 无法从合同可开票余额推导结算金额，请手工录入
  FINANCE_SETTLEMENT_AMOUNT_REQUIRED: 80004,
  // 结算金额必须大于 0
  FINANCE_SETTLEMENT_AMOUNT_INVALID: 80005,

  /* ---------- 9xxx 集成 ---------- */
  // 适配器未配置/未启用
  ADAPTER_NOT_CONFIGURED: 90001,

  /* ---------- 95xxx 采购 ---------- */
  // 当前采购单据状态不允许该操作
  PROCUREMENT_INVALID_STATE: 95001,
  // 供应商不存在或非供应商往来单位
  PROCUREMENT_SUPPLIER_INVALID: 95002,
  // 采购申请未审批通过，不能生成采购合同
  PROCUREMENT_REQUEST_NOT_APPROVED: 95003,
  // 出入库明细未匹配到存货台账，请先选择存货
  PROCUREMENT_STOCK_ITEM_UNRESOLVED: 95004,
  // 出库数量超过可用库存
  PROCUREMENT_STOCK_NOT_ENOUGH: 95005,

  /* ---------- 96xxx 招投标 / 门户 ---------- */
  // 当前招标项目状态不允许该操作
  TENDER_INVALID_STATE: 96001,
  // 已超过截止时间
  TENDER_DEADLINE_PASSED: 96002,
  // 报名未通过审核，不能投标
  TENDER_REGISTRATION_NOT_APPROVED: 96003,
  // 账号待审核或已停用，请联系采购方
  PORTAL_ACCOUNT_PENDING: 96004,
  // 账号已存在
  PORTAL_ACCOUNT_EXISTS: 96005,
  // 项目尚未定标
  TENDER_NOT_AWARDED: 96006,
  // 该账号已有报名/投标记录，不能删除，可改为停用
  PORTAL_ACCOUNT_HAS_RECORDS: 96007,
  // 当前账号没有该操作权限范围
  PORTAL_SCOPE_DENIED: 96008,
  // 当前账号未开通「项目进度」权限范围
  PORTAL_PROJECT_SCOPE_DENIED: 96009,

  /* ---------- 97xxx 资产与库存 ---------- */
  // 当前资产/库存单据状态不允许该操作
  ASSET_INVALID_STATE: 97001,
  // 存货/资产不存在
  ASSET_ITEM_NOT_FOUND: 97002,
  // 出库数量超过可用库存
  ASSET_STOCK_NOT_ENOUGH: 97003,
  // 编码已存在
  ASSET_CODE_DUPLICATE: 97004,
  // 仓库不存在或已停用
  ASSET_WAREHOUSE_INVALID: 97005,
  // 供应公司不存在或非供应商往来单位
  ASSET_SUPPLIER_INVALID: 97006,
  // 该实物尚未归还，不能再次借出
  ASSET_LOAN_NOT_RETURNED: 97007,
  // 库位不存在
  ASSET_LOCATION_INVALID: 97008,
  // BOM 不存在
  ASSET_BOM_NOT_FOUND: 97009,
  // 设备台账不存在
  ASSET_EQUIPMENT_NOT_FOUND: 97010,
  // 当前设备预警状态不允许该操作
  ASSET_EQUIPMENT_ALERT_INVALID_STATE: 97011,
  // 资产运维单据不存在或已删除
  ASSET_MAINT_NOT_FOUND: 97012,
  // 当前状态不允许该操作（含被引用禁删）
  ASSET_MAINT_INVALID_STATE: 97013,
  // 引用的主数据不存在或处于不可引用状态
  ASSET_MAINT_REF_INVALID: 97014,
  // 保养 / 验证前置守卫未通过
  ASSET_MAINT_GUARD_BLOCKED: 97015,
  // 唯一键冲突（单号 / 证书号 / 工装号 / 许可号 / 平台号）
  ASSET_MAINT_DUPLICATE: 97016,
  // 计量：送检机构不合格 / 证书版本冲突 / 豁免单无效 / 资源不存在
  METROLOGY_AGENCY_INVALID: 97017,
  METROLOGY_CERT_VERSION_CONFLICT: 97018,
  METROLOGY_EXEMPTION_INVALID: 97019,
  METROLOGY_RESOURCE_NOT_FOUND: 97020,
  METROLOGY_CHECK_INVALID: 97021,
  METROLOGY_CRM_INVALID: 97022,
  METROLOGY_TRACE_INVALID: 97023,
  METROLOGY_UNCERTAINTY_INVALID: 97024,
  // 设备不合规，检测任务 / 报告登记被拦截
  DETECTION_TASK_BLOCKED: 97025,
  // 扫到的编码解析不到资源（不存在 / 已删除 / 已报废）
  RESOURCE_SCAN_INVALID: 97026,
  // 盘点范围非法或范围内没有可盘点的资源
  RESOURCE_CHECK_INVALID: 97027,
  // 证书复核人不能是录入人本人
  METROLOGY_CERT_REVIEW_SOD: 97028,

  /* ---------- 98xxx 访客与安全 ---------- */
  // 当前访客单据状态不允许该操作
  VISITOR_INVALID_STATE: 98001,
  // 访客记录不存在
  VISITOR_NOT_FOUND: 98002,
  // 区域不存在或已停用
  VISITOR_ZONE_NOT_FOUND: 98003,
  // 该访客在黑名单中，禁止入内
  VISITOR_BLACKLISTED: 98004,
  // 不在允许的来访时间窗内
  VISITOR_OUT_OF_WINDOW: 98005,
  // 通行凭证无效
  VISITOR_CREDENTIAL_INVALID: 98006,
  // 该区域要求先签署保密协议
  VISITOR_NDA_REQUIRED: 98007,
  // 记录已存在
  VISITOR_DUPLICATE: 98008,
  // 无权访问该访客记录
  VISITOR_FORBIDDEN: 98011,
  // 通行凭证已过期或无效
  VISITOR_CREDENTIAL_EXPIRED: 98012,
  // 下载码无效或已使用
  PORTAL_DOWNLOAD_CODE_INVALID: 98013,
  // 保密协议签名校验失败
  VISITOR_NDA_SIGNATURE_INVALID: 98014,
  // 对外查询令牌无效 / 单号与手机号不匹配
  VISITOR_PUBLIC_TOKEN_INVALID: 98015,
  // 未找到该被访人
  VISITOR_HOST_NOT_FOUND: 98016,
  // 存在同名被访人，需补充部门消歧
  VISITOR_HOST_AMBIGUOUS: 98017,
  // 员工邀请链接无效或已过期
  VISITOR_INVITE_INVALID: 98018,
  // 预约人不具备该来访类型的预约资格（0.85.0 角色资格）
  VISITOR_HOST_NOT_ELIGIBLE: 98019,
  // 安全巡检单据不存在
  SAFETY_NOT_FOUND: 98020,
  // 当前安全巡检单据状态不允许该操作
  SAFETY_INVALID_STATE: 98021,
  // 当前工序状态不允许该操作
  TASK_PROCESS_INVALID_STATE: 60020,
  // 无权访问该角色分组的任务
  TASK_ROLE_GROUP_DENIED: 60021,
  TASK_ASSIGNMENT_REF_REQUIRED: 60022,
  TASK_ASSIGNMENT_REF_NOT_FOUND: 60023,
  TASK_ASSIGNMENT_REF_UNSUPPORTED: 60024,
  // 报告输出节点必须关联本任务下真实存在的报告
  TASK_TRACE_REPORT_NOT_FOUND: 60025,
  // 分包方/能力/委托人同意门禁未满足
  TASK_SUBCONTRACT_GATE: 60026,

  /* ---------- 99xxx 生产排程 / 项目 ---------- */
  // 当前排程单据状态不允许该操作
  PRODUCTION_INVALID_STATE: 99001,
  // 排程计划不存在
  PRODUCTION_PLAN_NOT_FOUND: 99002,
  // 排程明细不存在
  PRODUCTION_SCHEDULE_NOT_FOUND: 99003,
  // 排程存在资源冲突，无法发布
  PRODUCTION_SCHEDULE_CONFLICT: 99004,
  // 没有可排程的任务
  PRODUCTION_NO_TASK_TO_SCHEDULE: 99005,
  // 设备产能数据不存在
  PRODUCTION_CAPACITY_NOT_FOUND: 99006,
  // 当前项目状态不允许该操作
  PROJECT_INVALID_STATE: 99101,
  // 项目不存在
  PROJECT_NOT_FOUND: 99102,
  // 项目任务不存在
  PROJECT_TASK_NOT_FOUND: 99103,
  // 项目报价不存在
  PROJECT_QUOTE_NOT_FOUND: 99104,
  // 报价编制人不得审批自己的报价
  PROJECT_QUOTE_SOD: 99105,
  // 当前报价状态不允许该操作
  PROJECT_QUOTE_INVALID_STATE: 99106,
  // 该项目已存在同版本号的报价
  PROJECT_QUOTE_VERSION_DUPLICATE: 99107,
  // 费率卡不存在
  PROJECT_RATE_CARD_NOT_FOUND: 99108,
  // 费率取值不合法
  PROJECT_RATE_CARD_INVALID: 99109,
  // 工艺模板不存在
  PROJECT_TEMPLATE_NOT_FOUND: 99110,
  // 工艺模板数据不合法
  PROJECT_TEMPLATE_INVALID: 99111,
  // 评审轮次不存在
  PROJECT_REVIEW_NOT_FOUND: 99112,
  // 当前评审状态不允许该操作
  PROJECT_REVIEW_INVALID_STATE: 99113,
  // 评审意见不存在
  PROJECT_REVIEW_ITEM_NOT_FOUND: 99114,
  // 进度取值不合法
  PROJECT_PROGRESS_INVALID: 99115,
  // 成本记录不存在
  PROJECT_COST_NOT_FOUND: 99116,
  // 成本数据不合法
  PROJECT_COST_INVALID: 99117,
  // 结项单不存在
  PROJECT_CLOSURE_NOT_FOUND: 99118,
  // 结项门禁未通过
  PROJECT_CLOSURE_GATE_BLOCKED: 99119,
  // 当前结项状态不允许该操作
  PROJECT_CLOSURE_INVALID_STATE: 99120,
  // 套用工艺模板的数据不合法
  PROJECT_TEMPLATE_APPLY_INVALID: 99121,
  // 发运单不存在或已删除
  PROJECT_SHIPMENT_NOT_FOUND: 99122,
  // 当前发运单状态不允许该操作
  PROJECT_SHIPMENT_INVALID_STATE: 99123,
  // 发运单号已存在
  PROJECT_SHIPMENT_DUPLICATE: 99124,
  // WBS 工序流转不合法（状态 / 前置未完成 / 缺工时 / 回退无上一道）
  PROJECT_WBS_FLOW_INVALID: 99125,
  // 工序负责人必须关联系统账号
  PROJECT_TASK_OWNER_INVALID: 99126,

  /* ---------- 67xxx 模型中心统一状态机 ---------- */
  // 当前状态不允许该流转
  MC_TRANSITION_NOT_ALLOWED: 67001,
  // 缺少流转必填字段
  MC_TRANSITION_NEED_FIELDS: 67002,
  // 前置条件未满足，无法流转
  MC_TRANSITION_GUARD_BLOCKED: 67003,
  // 该单据类型未登记状态机
  MC_FLOW_NOT_REGISTERED: 67004,
  // 流转动作不存在
  MC_TRANSITION_ACTION_UNKNOWN: 67005,
  // 状态未登记中文标签
  MC_STATUS_LABEL_MISSING: 67006,
  // 该流转由审批引擎驱动，不接受人工流转
  MC_TRANSITION_ENGINE_BOUND: 67007,

  /* ---------- 68xxx 模型中心 · 数模资产与 CAM ---------- */
  // 单据不存在或已删除
  DIGITAL_ASSET_NOT_FOUND: 68001,
  // 当前状态不允许该操作（含被引用禁删）
  DIGITAL_ASSET_INVALID_STATE: 68002,
  // 引用的主数据不存在或处于不可引用状态
  DIGITAL_ASSET_REF_INVALID: 68003,
  // 数模文件未上传 / 校验和不符 / 路径非法
  DIGITAL_ASSET_FILE_INVALID: 68004,
  // 唯一键冲突（资产码+版本号 / 刀路号）
  DIGITAL_ASSET_DUPLICATE: 68005,

  /* ---------- 69xxx 模型中心 · MES 执行 ---------- */
  // 单据不存在或已删除
  MES_NOT_FOUND: 69001,
  // 当前状态不允许该操作（含被引用禁删）
  MES_INVALID_STATE: 69002,
  // 引用的主数据不存在或处于不可引用状态
  MES_REF_INVALID: 69003,
  // 开工 / 完工 / 校验前置守卫未通过
  MES_GUARD_BLOCKED: 69004,
  // 唯一键冲突（单号 / 材料牌号）
  MES_DUPLICATE: 69005,

  /* ---------- 91xxx 模型中心 · 质量体系 ---------- */
  // 单据不存在或已删除
  QMS_NOT_FOUND: 91001,
  // 当前状态不允许该操作（含被引用禁删）
  QMS_INVALID_STATE: 91002,
  // 引用的主数据不存在或处于不可引用状态
  QMS_REF_INVALID: 91003,
  // 判定 / 验证 / 关闭前置守卫未通过
  QMS_GUARD_BLOCKED: 91004,
  // 唯一键冲突（单号 / 文件号 / KPI 编码+期间）
  QMS_DUPLICATE: 91005,

  /* ---------- 92xxx 模型中心 · EHS ---------- */
  // 单据不存在或已删除
  EHS_NOT_FOUND: 92001,
  // 当前状态不允许该操作
  EHS_INVALID_STATE: 92002,
  // 引用的主数据不存在或处于不可引用状态
  EHS_REF_INVALID: 92003,
  // 执行销毁等前置守卫未通过（如未登记见证人）
  EHS_GUARD_BLOCKED: 92004,
  // 唯一键冲突（单号 / 点位+日期+班次 / 危化品编码）
  EHS_DUPLICATE: 92005,

  /* ---------- 93xxx 模型中心 · 集成适配 ---------- */
  // 连接 / 任务不存在或已删除
  INTG_NOT_FOUND: 93001,
  // 当前状态不允许该操作（任务已结束不可重试 / 连接已停用）
  INTG_INVALID_STATE: 93002,

  /* ---------- 66xxx 用户反馈 BBS ---------- */
  // 反馈不存在
  FEEDBACK_NOT_FOUND: 66001,
  // 当前反馈状态不允许该操作
  FEEDBACK_INVALID_STATE: 66002,
  // 无权操作该反馈
  FEEDBACK_PERMISSION_DENIED: 66003,
  // 提交过于频繁，请稍后再试
  FEEDBACK_RATE_LIMITED: 66004,

  /* ---------- 94xxx 知识库与文档中心 ---------- */
  // 文档/目录不存在
  KNOWLEDGE_NOT_FOUND: 94001,
  // 没有该文档的操作权限
  KNOWLEDGE_PERMISSION_DENIED: 94002,
  // 不支持该文件格式
  KNOWLEDGE_FILE_TYPE_UNSUPPORTED: 94003,
  // 文件超过允许的大小上限
  KNOWLEDGE_FILE_TOO_LARGE: 94004,
  // 当前文档状态不允许该操作
  KNOWLEDGE_INVALID_STATE: 94005,
  // 分享链接已过期或已被关闭
  KNOWLEDGE_LINK_EXPIRED: 94006,
  // 请先完成手机号验证
  KNOWLEDGE_LINK_VERIFY_REQUIRED: 94007,
  // 文档分类非法（存在子分类或被引用）
  KNOWLEDGE_CATEGORY_INVALID: 94008,
  // 验证码错误或已失效
  KNOWLEDGE_LINK_CODE_INVALID: 94009,
  FILEHUB_QUOTA_EXCEEDED: 94010,
  FILEHUB_ACL_DUPLICATE: 94011,
  FILEHUB_SHARE_DISABLED: 94012,
  FILEHUB_ACL_INVALID: 94013,
} as const

/** 后端错误码的联合类型（供 `code === ERR.X` 收窄 / 传给错误处理函数） */
export type ErrCode = (typeof ERR)[keyof typeof ERR]

export interface MenuNode {
  id: number
  parentId: number | null
  name: string
  titleKey: string
  path: string
  componentKey: string
  icon: string
  permission: string
  menuType: 'dir' | 'menu' | 'button'
  sort: number
  visible: number
  children?: MenuNode[]
}

export interface UserPrefs {
  theme?: string
  locale?: string
  density?: string
  accent?: string
  navCollapsed?: boolean
  [key: string]: unknown
}

/** 0.41.0 角色导航预设（角色级配置、全员共享）：默认展开分区 + 默认常用页 */
export interface NavPreset {
  /** 顶层分区菜单的 `name`（不是 id）；空串 = 不指定 */
  openZone: string
  /** 菜单页 `path`，最多 20 条 */
  favorites: string[]
}

export interface UserProfile {
  id: number
  username: string
  name: string
  deptId?: number | null
  deptName?: string | null
  dept_id?: number | null
  dept_name?: string | null
  email?: string
  mobile?: string
  avatarUrl?: string
  avatar_url?: string
  mfaEnabled?: boolean
  roles: string[]
  perms: string[]
  prefs?: UserPrefs
  menus?: MenuNode[]
  allMenuPaths?: string[]
  /** B14：邮箱验证码自助注册的「待开通」账号（挂着 pending 角色且没有任何权限点） */
  pendingActivation?: boolean
  /** SSO 联合认证（bizSys → MeetingRoom）总开关：侧栏据此注入「会议系统」入口 */
  ssoMeetingEnabled?: boolean
  /** 0.41.0：按启用角色合并、并已按本人可见菜单过滤后的导航预设 */
  navPreset?: NavPreset
}

/** 批次B 个人档案（GET /auth/profile） */
export interface ProfileInfo {
  id: number
  username: string
  name: string
  mobile: string
  email: string
  employeeNo: string
  hireDate: string
  jobLevel: string
  avatarUrl: string
  deptName: string
  leaderName: string
  mfaEnabled: boolean
  roles: string[]
  /** 0.31.0：已绑员工档案 → 电话 / 邮箱由 HR 档案维护，本人只读 */
  employeeBound?: boolean
}

export interface EmergencyContact {
  id: number
  name: string
  relation: string
  phone: string
  remark: string
  createTime: string
}

export interface BankAccount {
  id: number
  bankName: string
  cardNo: string
  cardLast4: string
  holderName: string
  createTime: string
}

export interface StepUpResult {
  stepUpToken: string
  expiresIn: number
}

export interface LoginResult {
  access_token: string
  refresh_token: string
  token_type: string
  /** 是否为「记住登录状态」的长期会话 */
  remember?: boolean
  user: UserProfile
}

/** 登录第二步（用户已开启 MFA）：密码通过但未签发 token */
export interface MfaChannel {
  channel: 'sms' | 'email'
  target: string
}

export interface MfaChallenge {
  mfaRequired: true
  mfaToken: string
  channels: MfaChannel[]
}

export type LoginOutcome = LoginResult | MfaChallenge

export interface CaptchaResult {
  captchaId: string
  svg: string
  /** 仅非生产环境（ENV != prod）回显，便于自动化测试 */
  debugText?: string
}

export interface MfaSendResult {
  sent: boolean
  cooldown: number
  mode: 'real' | 'debug'
  /** 仅非生产环境（ENV != prod）回显 */
  debugCode?: string
}

/** B14：邮箱验证码登录的验证码发送结果 */
export interface EmailCodeResult {
  sent: boolean
  cooldown: number
  mode: 'real' | 'debug'
  /** 掩码后的收件邮箱 */
  target: string
  /** 仅非生产环境（ENV != prod）回显 */
  debugCode?: string
}

/** B14：邮箱验证码登录 + 域名白名单自动注册的配置 */
export interface EmailLoginSettings {
  enabled: boolean
  autoRegister: boolean
  notifyAdmins: boolean
  domains: string[]
}

export interface RefreshResult {
  access_token: string
  /** 轮换后的新 refresh token —— 必须存回，否则下次刷新会拿已吊销的旧 token */
  refresh_token?: string
  remember?: boolean
  user: UserProfile
}

export interface AdminUser {
  id: number
  username: string
  name: string
  deptId: number | null
  deptName: string | null
  mobile: string
  email: string
  status: 'enabled' | 'disabled'
  employeeNo?: string
  hireDate?: string
  jobLevel?: string
  /** 0.31.0：账号是否已绑员工档案（已绑 → 主数据由 HR 档案派生，账号侧只读） */
  employeeBound?: boolean
  employeeId?: number | null
  roles: string[]
  roleIds?: number[]
  createTime: string
  lastLoginAt?: string | null
}

export interface Role {
  id: number
  code: string
  name: string
  dataScope: string
  status: string
  /** 访客预约资格（0.85.0）：all / no_vehicle / none */
  visitBookScope: string
  /** 中心审批视图可见业务中心码 CSV（如 wt,mc），空=不开放 */
  centerScope?: string
  remark: string
  menuIds: number[]
  createTime: string
}

export interface DictItem {
  id?: number
  dictTypeCode?: string
  label: string
  labelEn: string
  value: string
  sort: number
  status: string
  extra: string
}

export interface DictType {
  id: number
  code: string
  name: string
  remark: string
  items: DictItem[]
}

export interface DictItemOption {
  label: string
  labelEn: string
  value: string
  extra: string
}

export interface NumberRule {
  id: number
  bizType: string
  categoryKey: string
  prefix: string
  dateFormat: string
  yearDigits: number
  monthDigits: number
  dayDigits: number
  seqLen: number
  seqStart: number
  separator: string
  resetCycle: string
  enabled: number | boolean
  example: string
  preview?: string
}

export interface AuditLog {
  id: number
  username: string
  module: string
  action: string
  bizType: string
  bizId: number | string | null
  detail: string
  /** B9：字段级证据（变更字段 / 旧值 → 新值 / 原因） */
  fieldName: string
  oldValue: string | null
  newValue: string | null
  reason: string | null
  userAgent: string
  /** B9：证据链（链序号 / 行哈希 / 算法） */
  chainSeq: number | null
  rowHash: string
  hashAlg: string
  traceId: string
  ip: string
  /** IP 属地（离线 ip2region 库解析，如「安徽省 宣城市」；内网 / 本机另有文案） */
  ipRegion?: string
  createTime: string
}

/**
 * 审计写入失败台账（`sys_audit_failure`）—— **证据缺口可见化**。
 *
 * 该表此前只有写入、没有任何查询端点：缺口写进去了但没人看得见，等于没有可发现性
 * （合规上「审计开了不等于合格」）。继承 `AppendOnlyModel`，只追加、不可改删。
 */
export interface AuditFailureRow {
  id: number
  userId: number | null
  module: string
  action: string
  bizType: string
  bizId: number | null
  /** 失败原因（后端异常摘要） */
  error: string
  /** 尝试写入的链上序号（0 = 未知） */
  attemptedSeq: number
  detail: string
  createTime: string
}

/** 登录日志（sys_login_log） */
export interface LoginLog {
  id: number
  username: string
  success: number
  reason: string
  ip: string
  /** IP 属地（离线 ip2region 库解析） */
  ipRegion?: string
  userAgent: string
  createTime: string
}

export interface Dept {
  id: number
  parentId: number | null
  name: string
  code: string
  sort: number
  children?: Dept[]
  /** B10-1 组织架构扩展 */
  status?: string
  deptType?: string
  deptTypeText?: string
  siteCode?: string
  address?: string
  managerId?: number | null
  managerName?: string
  effectiveFrom?: string | null
  effectiveTo?: string | null
  memberCount?: number
  positionCount?: number
  createTime?: string
}

export type FlowNodeType = 'approval' | 'condition' | 'cc' | 'executor'
export type FlowSignMode = 'or' | 'and' | 'sequential'
/** 节点字段权限：editable 可编辑 / viewonly 仅可见 / hidden 不可见 */
export type FlowFieldPermission = 'editable' | 'viewonly' | 'hidden'
export type FlowFieldPermissions = Record<string, FlowFieldPermission>
/** 审批人类型：固定人/角色 + 组织任职（DEPT_LEADER 本部门负责人 / PARENT_DEPT_LEADER 上级部门负责人 / SUPERVISOR_CHAIN 逐级上级） */
export type FlowApproverType =
  | 'USER'
  | 'ROLE'
  | 'INITIATOR'
  | 'DEPT_LEADER'
  | 'DEPT_LEADER_SPECIFIC'
  | 'PARENT_DEPT_LEADER'
  | 'SUPERVISOR_CHAIN'
  /** 按表单字段解析：approverValue 为流程变量名（见 variablesSchema） */
  | 'FORM_USER'
  | 'FORM_ROLE'
  | 'FORM_DEPT_LEADER'

export interface FlowBranch {
  expr: { field: string; op: string; value: unknown }
  targetSeq: number
}

export interface FlowNode {
  seq: number
  nodeName: string
  nodeType?: FlowNodeType
  signMode?: FlowSignMode
  approverType: FlowApproverType
  approverValue: string | number
  approverName?: string
  chainLevels?: number | null
  branches?: FlowBranch[] | null
  defaultSeq?: number | null
  /** 该节点对表单字段的权限（仅审批/办理节点有意义） */
  fieldPermissions?: FlowFieldPermissions | null
  fieldNodeRequired?: Record<string, boolean> | null
  fieldMustModify?: Record<string, boolean> | null
  notificationConfig?: {
    sendEmail?: {
      enabled?: boolean
      trigger?: 'on_enter' | 'on_complete'
      recipient_type?: 'org_user' | 'form_field'
      user_ids?: number[]
      field_key?: string
      subject?: string
      body?: string
    }
    notifyApplicantOnEnter?: { enabled?: boolean; subject?: string; body?: string }
  } | null
}

/** 流程通用选项（对应企业微信的流程设置项）；未配置 = 保持系统默认行为 */
export interface FlowDefinitionOptions {
  /** 审批意见必填 */
  commentRequired?: boolean
  /** 审批意见需签名 */
  commentSignRequired?: boolean
  /** 允许加签 */
  allowAddSign?: boolean
  /** 通过后申请人可撤销 */
  allowWithdrawAfterApproved?: boolean
  /** 审批人可修改流程 */
  allowModifyFlow?: boolean
  /** 审批人可修改抄送 */
  allowModifyCc?: boolean
  /** 办理意见必填 */
  executorCommentRequired?: boolean
  /** 办理人可修改表单 */
  executorCanModify?: boolean
  /** 允许他人代提交 */
  allowProxySubmit?: boolean
  /** 明细表权限控制 */
  detailTablePermission?: boolean
  commentRejectRequired?: boolean
  allowTransfer?: boolean
  approverEmptyAction?: 'auto_approve' | 'transfer' | 'admin_handover'
  approverEmptyTransferUserId?: number | null
  handlerEmptyAction?: 'auto_approve' | 'transfer' | 'admin_handover'
  handlerEmptyTransferUserId?: number | null
  duplicateApproverMode?: 'first_only' | 'consecutive_only' | 'every_node'
}

/** LogicFlow getGraphData 兼容结构（后端 process_graph 原样存储） */
export interface FlowGraphNode {
  id: string
  type: string
  x: number
  y: number
  text?: string
  properties?: Record<string, unknown>
}

export interface FlowGraphEdge {
  id?: string
  /** 缺省时 LogicFlow 无法按 model.type 找到边视图，导致边不渲染 */
  type?: string
  sourceNodeId: string
  targetNodeId: string
  properties?: Record<string, unknown>
}

export interface FlowGraphData {
  nodes: FlowGraphNode[]
  edges: FlowGraphEdge[]
}

export interface FlowDef {
  id: number
  code: string
  name: string
  bizType: string
  /** 定义版本号（同 code 递增，从 1 起） */
  version?: number
  /** 同 code 最新版本号（列表接口给出，用于标记历史版本） */
  latestVersion?: number
  enabled: boolean | number
  remark?: string
  variablesSchema?: Record<string, unknown> | null
  /** 流程通用选项（意见必填 / 允许加签 / 通过后可撤销 …） */
  options?: FlowDefinitionOptions | null
  processGraph?: FlowGraphData | null
  nodes: FlowNode[]
}

/** 保存流程定义的返回：有进行中实例时自动另存新版本 */
export interface FlowDefSaveResult extends FlowDef {
  newVersion?: boolean
  runningCount?: number
}

/** 流程包导入结果（POST /approval/packages/import） */
export interface FlowPackageImportResult {
  schema: string
  total: number
  created: number
  updated: number
  formCreated: number
  formUpdated: number
  errors: string[]
  dryRun: boolean
}

/** POST /approval/preview 的分支预演结果 */
export interface FlowPreviewNode {
  seq: number
  nodeName: string
  nodeType: FlowNodeType
  signMode: FlowSignMode
  /** 按当前发起人 / 条件变量预估的审批人姓名（0.100.2 起后端下发，未解析到时为空） */
  approverNames?: string[]
  approverNote?: string
}

export interface FlowPreviewResult {
  definitionCode: string
  variables: Record<string, unknown>
  route: FlowPreviewNode[]
}

export interface Customer {
  id: number
  version?: number
  customerNo: string
  name: string
  partnerType: 'customer' | 'supplier' | 'both'
  code: string
  customerType: string
  taxNo: string
  /** 旧证税号：跳过 18 位统一社会信用代码校验（FB202612170001 §四.4） */
  taxLegacy?: boolean
  grade: string
  status: 'enabled' | 'disabled'
  address: string
  country: string
  province: string
  city: string
  bankName: string
  bankAccount: string
  payOrg: string
  contactPerson: string
  contactPhone: string
  licenseFileId: string | number | null
  supplyCategory: string
  supplyCategories?: string[]
  supplierRating: string
  remark: string
  createTime: string
  updateTime: string
}

export interface OptionItem {
  id: number | string
  label: string
  sub?: string
}

/** /crm/customers/options carries extra payload for form auto-fill */
export interface CustomerOption extends OptionItem {
  partnerType?: string
  payOrg?: string
  taxNo?: string
  contactPerson?: string
  contactPhone?: string
}

/** /contract/contracts/options carries the bound customer for chain display */
export interface ContractOption extends OptionItem {
  customerId?: number | null
  customerName?: string
  paymentOrg?: string
}

export interface CustomerSummary {
  contractCount: number
  contractTotal: number | string
  taskCount: number
  settledTotal: number | string
  paidTotal: number | string
  purchaseContractCount: number
  purchaseTotal: number | string
}

export interface CustomerDetail extends Customer {
  summary?: CustomerSummary
}

/** 往来单位联系人（crm_partner_contact） */
export interface PartnerContact {
  id?: number
  customerId?: number
  name: string
  position: string
  phone: string
  email: string
  isPrimary: boolean
  remark: string
  createTime?: string
}

/** 往来单位附件（crm_partner_attachment） */
export interface PartnerAttachment {
  id: number
  customerId: number
  category: string
  fileName: string
  size: number
  contentType: string
  remark: string
  uploaderName: string
  createTime: string
}

/** GET /crm/customers/{id}/procurement：供应商采购清单 */
export interface PartnerProcurement {
  contracts: {
    id: number
    contractNo: string
    name: string
    amount: number | null
    status: string
    signDate: string
    createTime: string
  }[]
  requests: {
    id: number
    requestNo: string
    title: string
    status: string
    createTime: string
  }[]
}

export interface Attachment {
  id: number | string
  fileName: string
  size: number
  category?: string
}

export type ContractStatus = 'draft' | 'approving' | 'approved' | 'rejected' | 'voided'

export interface ContractDeliverable {
  id?: number
  contractId?: number
  deliverableNo?: string
  finalTaskType?: string
  center?: string
  name: string
  category?: string
  qty?: number | null
  unit?: string
  milestoneName?: string
  dueOffsetDays?: number | null
  dueDate?: string | null
  acceptanceStd?: string
  remark?: string
  sortNo?: number
  attachments?: Attachment[]
}

export interface Contract {
  id: number
  contractNo: string
  name: string
  customerId: number
  customerName: string
  contractType: string
  subjectType: string
  amount: number | null
  startDate: string
  endDate: string
  payCycle: string
  delivery: string
  sealType: string
  handlerId: number | null
  handlerName: string
  frameworkNo: string
  paymentOrg: string
  contactPerson: string
  contactPhone: string
  remark: string
  status: ContractStatus
  flowInstanceId: number | null
  /** 0.28.0 来源报价单（与报价单 contractId 双向链） */
  quotationId?: number | null
  finalTaskType?: string
  bizBlock?: string
  leadCenter?: string
  isSubcontract?: boolean
  subcontractScope?: string
  deliverables?: ContractDeliverable[]
  attachments: Attachment[]
  /** 乐观锁版本号（后端 BaseModel.version）：编辑页必须回传，否则并发保存会静默覆盖 */
  version: number
  createTime: string
  updateTime: string
}

export type TaskStatus =
  | 'draft'
  | 'approving'
  | 'rejected'
  | 'in_progress'
  | 'finished'
  | 'settled'
  | 'stopped'

export interface Task {
  entrustId?: number | null
  parentTaskId?: number | null
  projectId?: number | null
  deliverableId?: number | null
  executorId?: number | null
  executorName?: string
  id: number
  taskNo: string
  taskName: string
  taskType: string
  taskTypeLabel?: string
  contractId: number | null
  contractNo: string
  customerId: number | null
  customerName: string
  bizBlock: string
  bizBlockLabel?: string
  deptId: number | null
  deptName: string
  ownerId: number | null
  ownerName: string
  content: string
  partySystem: string
  receiver: string
  receiverUnit: string
  planFinishDate: string
  status: TaskStatus
  /** 财务进度（结算单状态）：invoiced=已开票 / paid=已到账，用于列表徽标 */
  settleStatus?: string
  reportCount: number
  sampleCount: number
  /** 计划开始日期（B5） */
  planStartDate?: string
  /** 预计工时（小时），排程用（B5） */
  durationHours?: number
  /** 进度百分比 0-100（B5） */
  progress?: number
  /** 优先级 1(最高)~9(最低)（B5） */
  priority?: number
  /** 角色分组 sim/model/test/outsource（B5） */
  roleGroup?: string
  roleGroupText?: string
  /** 当前工序编码（B5） */
  processStage?: string
  /** CFD 网格数（万单元）（B5） */
  meshCount?: number | null
  /** 求解器（B5） */
  solver?: string
  /** 算力资源池（B5） */
  computeResource?: string
  computeCores?: number
  computeNodes?: number
  /** 乐观锁版本号（后端 BaseModel.version）：编辑页必须回传，否则并发保存会静默覆盖 */
  version: number
  createTime: string
  updateTime: string
  items?: TaskItem[]
  samples?: TaskSample[]
  logs?: TaskLog[]
  flow?: TaskFlowInfo | null
}

/** 工序流转（B5）：task_process */
export interface TaskProcess {
  id: number
  taskId: number
  seq: number
  processCode: string
  processName: string
  status: 'pending' | 'running' | 'done' | 'skipped'
  statusText?: string
  isCurrent: boolean
  plannedStart: string
  plannedEnd: string
  actualStart: string
  actualEnd: string
  operatorId: number | null
  operatorName: string
  deptId: number | null
  deptName: string
  remark: string
}

/** 七维分配（B5）：task_assignment */
export interface TaskAssignment {
  id: number
  taskId: number
  dimension: 'person' | 'equipment' | 'material' | 'method' | 'env' | 'test' | 'safety' | 'vehicle'
  dimensionText?: string
  resourceId: number | null
  /** 资源是否已关联主数据（0.32.0：人 / 机 / 料 / 样车必须关联） */
  resourceLinked?: boolean
  resourceCode: string
  resourceName: string
  qty: number
  unit: string
  status: 'pending' | 'allocated' | 'confirmed' | 'rejected'
  statusText?: string
  assignerId: number | null
  assignerName: string
  plannedAt: string
  confirmedAt: string
  docId?: number | null
  instrumentId?: number | null
  envZone?: string
  remark: string
}

/** 全过程追溯节点（B5）：task_trace */
export interface TaskTrace {
  id: number
  taskId: number
  nodeCode: string
  nodeName: string
  nodeText?: string
  seq: number
  happenAt: string
  refNo: string
  /** 「报告输出」节点解析到的报告（权威状态来自 rpt_report，0.33.0） */
  refId?: number | null
  refStatus?: string
  refLinked?: boolean
  operatorId: number | null
  operatorName: string
  remark: string
}

/** 任务操作流程图节点（B5）：工序 + 追溯合并 */
export interface OperationFlowNode {
  type: 'process' | 'trace'
  code: string
  name: string
  status: string
  statusText: string
  seq: number
  plannedStart?: string
  plannedEnd?: string
  actualStart?: string
  actualEnd?: string
  happenAt?: string
  refNo?: string
  /** 追溯节点「报告输出」解析到的报告（0.33.0） */
  refId?: number | null
  refStatus?: string
  operatorName: string
  remark: string
}

export interface OperationFlow {
  taskId: number
  taskNo: string
  taskName: string
  status: string
  processStage: string
  currentNode: OperationFlowNode | null
  nodes: OperationFlowNode[]
  total: number
}

/** 任务详情附带的立项流程实例信息（GET /tasks/{id} 返回的 flow 字段） */
export interface TaskFlowInfo {
  instanceId: number
  status: string
  definitionCode: string
  timeline: TimelineRecord[]
}

export interface TaskItem {
  id?: number
  itemCode: string
  name: string
  std: string
  dept: string
  inspector: string
  qty: number | string
  settleType: string
  needReport: boolean
  reportNo?: string
  reportStatus?: string
}

export interface TaskSample {
  id?: number
  sampleNo: string
  name: string
  model: string
  vin: string
  vehicleType: string
  sampleDate: string
  inStock: 'in' | 'out'
  /** 未确认（registered）的出入库单；存在时样品处于「确认中」 */
  pendingOrder?: StockOrderRef | null
  /** 单向关联的样件台账（ast_prototype）；未匹配到台账时为空 */
  prototypeId?: number | null
  prototypeCode?: string
}

/** 样品流转轨迹行（任务样品出入库 / 样件借出归还 / 访客交接 合并后的只读时间线） */
export interface SampleMovement {
  source: 'task_sample' | 'prototype_loan' | 'visitor_handover'
  action: string
  at: string
  refNo: string
  sampleNo: string
  sampleName: string
  operatorName: string
  counterparty: string
  remark: string
}

/** 跨任务样品列表行（GET /task/samples） */
export interface SampleRow extends TaskSample {
  id: number
  taskId: number
  taskNo: string
  taskName: string
  customerName: string
  createTime: string
}

export interface TaskLog {
  id: number
  sampleNo?: string
  action: string
  operatorName: string
  createTime: string
  remark: string
}

export interface TaskCounts {
  [status: string]: number
}

export type ApprovalAction =
  | 'start'
  | 'agree'
  | 'reject'
  | 'withdraw'
  | 'add_sign'
  | 'transfer'
  | 'cc'
  | 'route'
  | 'edit'

export interface ApprovalTask {
  id: number
  instanceId: number
  bizType: string
  bizId: number
  title: string
  status: string
  nodeName: string
  nodeType?: string
  taskKind?: string
  comment: string
  initiatorName: string
  assigneeName: string
  unreadCount?: number
  instanceStatus?: string
  createTime: string
  actedAt: string | null
  /** E1：流程通用选项 —— 审批意见必填 */
  commentRequired?: boolean
  /** E1：流程通用选项 —— 审批意见需签名 */
  commentSignRequired?: boolean
  /** E1：流程通用选项 —— 办理意见必填 */
  executorCommentRequired?: boolean
  /** E1：流程通用选项 —— 允许加签 */
  allowAddSign?: boolean
  commentRejectRequired?: boolean
  allowTransfer?: boolean
}

export interface TimelineRecord {
  action: ApprovalAction
  operatorName: string
  nodeName: string
  seq?: number
  comment: string
  payload?: Record<string, unknown> | null
  at: string
}

export interface ApprovalTimeline {
  instanceId: number
  status: string
  currentNode: string
  records: TimelineRecord[]
}

export interface ApprovalInstanceDetail {
  instanceId: number
  bizType: string
  bizId: number
  title: string
  status: string
  initiatorName: string
  currentNode: string
  currentNodeIds?: number[]
  variables?: Record<string, unknown> | null
  definitionCode?: string
  processGraph?: FlowGraphData | null
  snapshot: Record<string, unknown> | null
  timeline?: TimelineRecord[]
}

/** GET /approval/cc 抄送条目 */
export interface ApprovalCcItem {
  id: number
  instanceId: number
  bizType: string
  bizId: number
  title: string
  instanceStatus: string
  nodeName: string
  initiatorName: string
  readAt: string
  createTime: string
}

/** Finance module — camelCase per backend convention */
export type SettlementStatus = 'approving' | 'pending' | 'invoicing' | 'invoiced' | 'paid' | 'rejected'

export interface Settlement {
  id: number
  settlementNo: string
  taskId: number
  taskNo: string
  customerId?: number | null
  customerName: string
  contractId?: number | null
  contractNo: string
  amount: number | null
  /** 0.28.0 推导基数（合同可开票余额快照） */
  baseAmount?: number | string | null
  /** 0.28.0 人工调整累计（可正可负） */
  adjustAmount?: number | string | null
  invoiceableAmount: number | string
  status: SettlementStatus
  statusText?: string
  remark: string
  approvalInstanceId?: number | null
  /** 客户确认状态：''=未发送 pending=待确认 confirmed=已确认 objected=有异议 */
  confirmStatus?: '' | 'pending' | 'confirmed' | 'objected'
  confirmBy?: string
  confirmTime?: string
  confirmNote?: string
  createBy: string | number
  createTime: string
}

export interface SettlementConfirmRecord {
  id: number
  action: 'send' | 'confirm' | 'object'
  operatorName: string
  receiverName: string
  note: string
  createTime: string
}

/** 0.28.0 结算金额调整留痕（derive 推导 / manual 人工调整） */
export interface SettlementAdjustRecord {
  id: number
  action: 'derive' | 'manual'
  beforeAmount: number | string | null
  afterAmount: number | string | null
  delta: number | string | null
  baseAmount: number | string | null
  reason: string
  operatorName: string
  createTime: string
}

export interface Invoice {
  id: number
  settlementId?: number
  invoiceNo: string
  amount: number | null
  invoiceDate: string
  status: string
}

export type InvoiceStatus = 'approving' | 'issued'

export interface InvoiceListItem {
  id: number
  invoiceNo: string
  settlementId: number
  settlementNo: string
  taskNo: string
  contractId?: number | null
  customerId?: number | null
  customerName: string
  amount: number | null
  taxRate?: number | null
  buyerName?: string
  sellerName?: string
  invoiceDate: string
  status: InvoiceStatus
  statusText?: string
  createBy: string | number
  createTime: string
}

export interface Payment {
  id: number
  paymentNo: string
  settlementId: number
  settlementNo: string
  contractId?: number | null
  customerId?: number | null
  payType: string
  payerName: string
  payerAccount: string
  amount: number | null
  bank: string
  paidAt: string
  /** draft 待复核 / approving 复核中 / confirmed 已确认 / rejected 已驳回 */
  status?: string
  statusText?: string
  flowInstanceId?: number | null
  remark: string
  createBy: string | number
  createTime: string
}

/** 关联结算单摘要（0.75.0 发票 / 到账详情抽屉） */
export interface SettlementBrief {
  id: number
  settlementNo: string
  status: string
  amount: number | null
  customerName: string
  taskNo: string
  contractNo: string
  contractId?: number | null
  customerId?: number | null
}

export interface InvoiceDetail extends InvoiceListItem {
  settlement: SettlementBrief | null
}

export interface PaymentDetail extends Payment {
  customerName: string
  taskNo: string
  settlement: SettlementBrief | null
}

export interface SettlementDetail extends Settlement {
  invoices: Invoice[]
  payments: Payment[]
  paidAmount?: number | null
  timeline?: TimelineRecord[]
  confirmRecords?: SettlementConfirmRecord[]
  /** 0.28.0 当前合同可开票余额（排除本单） */
  contractBalance?: number | string | null
  /** 0.28.0 金额调整留痕 */
  adjustRecords?: SettlementAdjustRecord[]
}

export interface SettlementTaskOption {
  value: number
  label: string
  sub?: string
  /** 0.28.0 按合同可开票余额给出的建议结算金额（0 = 无法推导，需手工录入） */
  suggestedAmount?: number | string | null
}

/** GET /contract/contracts/{id}/finance-summary */
export interface ContractFinanceSummary {
  contractAmount: number | string
  settledTotal: number | string
  invoicedTotal: number | string
  paidTotal: number | string
  settlementCount: number
  invoiceCount: number
  paymentCount: number
}

/** Report module — camelCase per backend convention */
export type ReportStatus =
  | 'uploaded'
  | 'approving'
  | 'approved'
  | 'rejected'
  | 'sealing'
  | 'seal_approved'
  | 'sealed'

export interface Report {
  id: number
  reportNo: string
  taskId: number
  taskNo: string
  taskItemId: number
  itemName: string
  contractId?: number | null
  contractNo?: string
  customerId?: number | null
  customerName: string
  fileName: string
  status: ReportStatus
  statusText?: string
  pdfReady?: boolean
  sealBy?: string
  sealTime?: string
  remark?: string
  conclusion?: string
  approvalInstanceId?: number | null
  createBy: string
  createTime: string
}

export interface ReportDetail extends Report {
  timeline?: TimelineRecord[]
  hasSubcontract?: number
  subcontractNote?: string
}

export interface ReportItemOption {
  value: number
  label: string
  sub?: string
}

/** In-app notification from /admin/notifies */
export interface NotifyItem {
  id: number
  title: string
  content: string
  bizType: string
  bizId: number | null
  link: string
  readFlag: boolean
  createTime: string
}

/** 消息中心页签计数（GET /admin/notifies/counts） */
export interface NotifyCounts {
  all: number
  unread: number
  byBizType: Record<string, number>
}

/** Dashboard widget layout entry, persisted in user prefs (`dashboard` key, JSON string) */
export interface DashboardWidgetPref {
  key: string
  visible: boolean
}

export interface DashboardPrefs {
  widgets: DashboardWidgetPref[]
}

/** Query params following the contract search convention */
export interface ListQuery {
  page?: number
  size?: number
  q?: string
  status?: string
  sort?: string
  filters?: Record<string, string | number | boolean | undefined>
  range?: Record<string, string>
  [key: string]: unknown
}

/* ---------- OA ---------- */

export type OaFieldType =
  | 'text'
  | 'textarea'
  | 'number'
  | 'money'
  | 'date'
  | 'daterange'
  | 'select'
  | 'radio'
  | 'checkbox'
  | 'file'
  | 'user'
  | 'resource'
  | 'divider'
  | 'text_block'
  // E1（企业微信移植）：明细表 / 公式 / 手机号 / 位置 / 假勤原子 / 人事原子
  | 'table'
  | 'formula'
  | 'phone'
  | 'location'
  | 'attendance'
  | 'hr_ref'
  | 'email'
  | 'plain_amount'
  | 'section_title'
  | 'datetime'
  | 'time'
  | 'leave_calendar'
  | 'serial_no'
  | 'multi_select'
  | 'switch'
  | 'dept_picker'
  | 'contact'
  | 'record_set'
  | 'image'
  | 'smart_receipt'
  | 'related_form'

export type OaConditionOp =
  | 'eq'
  | 'ne'
  | 'gt'
  | 'gte'
  | 'lt'
  | 'lte'
  | 'in'
  | 'contains'
  | 'between'
  | 'empty'
  | 'not_empty'

export interface OaConditionRule {
  /** 引用控件 key；rules 非空时本条是条件组，field 可空 */
  field?: string
  op: OaConditionOp
  /** 标量或数组（between 用 [下限, 上限]，in 用候选集合） */
  value?: unknown
  /** 条件组的组合逻辑（仅 rules 非空时生效） */
  logic?: 'and' | 'or'
  /** 子条件（嵌套条件组） */
  rules?: OaConditionRule[]
}

export interface OaConditionGroup {
  logic: 'and' | 'or'
  rules: OaConditionRule[]
}

export type OaResourceType = 'customer' | 'contract' | 'task' | 'report' | 'dept' | 'user' | 'oa_instance'

export interface OaFieldMapping {
  /** 资源字段 key（来自 /oa/resources/meta 的 fields） */
  from: string
  /** 本表单控件 key */
  to: string
}

export interface OaCascade {
  /** 父控件 key */
  parent: string
  /** 父值 → 可选选项 */
  map: Record<string, string[]>
}

export interface OaResourceValue {
  id: number
  name: string
}

export interface OaField {
  id?: string
  key: string
  label: string
  type: OaFieldType
  sectionId?: string
  required?: boolean
  visible?: boolean
  printable?: boolean
  readonly?: boolean
  props?: Record<string, unknown>
  options?: string[]
  placeholder?: string
  maxlength?: number | null
  exposeVariable?: boolean
  /** 栅格宽度：旧版 12/24；TPC 桌面/移动独立配置 */
  span?: 12 | 24 | { desktop: number; mobile: number; tablet?: number } | null
  description?: string
  defaultValue?: unknown
  /** 条件显示：不满足则隐藏（提交时忽略） */
  showWhen?: OaConditionGroup | null
  /** 条件必填：满足时按必填校验 */
  requiredWhen?: OaConditionGroup | null
  /** 条件只读：满足时禁用编辑（前端约束） */
  readonlyWhen?: OaConditionGroup | null
  optionsSource?: 'manual' | 'dict' | 'option_set'
  dictType?: string
  cascade?: OaCascade | null
  /** type=resource 时的资源类型 */
  resource?: OaResourceType | ''
  /** 资源选中后的带出字段映射 */
  mappings?: OaFieldMapping[]
  /** type=table 时的明细子列 */
  columns?: OaColumn[]
  /** type=formula 时的计算表达式（引用本表字段 key） */
  formula?: string
  /** type=attendance / hr_ref 时的原子控件类型 */
  refType?: OaRefType
  /** type=resource 时允许关联的表单 key 列表（企微「关联审批单」） */
  relatedFormKeys?: string[]
  /** E1：人员控件可多选（企微「成员」多选） */
  multiple?: boolean
  /** E1：节点字段权限判定为只读（服务端掩码后下发） */
  readOnly?: boolean
}

/** 明细表子列 */
export interface OaColumn {
  key: string
  label: string
  type: OaFieldType
  options?: string[]
  required?: boolean
  placeholder?: string
  defaultValue?: unknown
  props?: Record<string, unknown>
}

export interface OaFormSection {
  id: string
  title: string
  collapsed?: boolean
  showWhen?: OaConditionGroup | null
}

export interface OaPrintConfig {
  enabled?: boolean
  pageSize?: 'A4' | 'A3'
  orientation?: 'portrait' | 'landscape'
  marginMm?: number
  showTitle?: boolean
  showDescription?: boolean
  showInitiator?: boolean
  showPrintTime?: boolean
  showApprovalHistory?: boolean
}

export interface OaAttachmentFile {
  id: number
  name: string
  url: string
  size?: number
  contentType?: string
  instanceId?: number | null
}

export interface OaRecordSet {
  id: number
  key: string
  name: string
  columns: { key: string; label: string; span?: number; sort?: number }[]
  dataScope: 'mixed' | 'company' | 'personal'
  status: 'enabled' | 'disabled'
}

export interface OaRecordValue {
  id?: number
  rowCode?: string
  data: Record<string, unknown>
  label?: string
  source?: 'company' | 'personal'
}

/** 原子控件类型：假勤（考勤/请假/补卡）与人事（入职/转正/调岗/离职） */
export type OaRefType =
  | 'attendance'
  | 'vacation'
  | 'punch'
  | 'onboard'
  | 'regular'
  | 'transfer'
  | 'resign'

export interface OaResourceMeta {
  type: OaResourceType
  label: string
  fields: { key: string; label: string }[]
}

export interface OaResourceItem {
  id: number
  label: string
  sub: string
  fields: Record<string, unknown>
}

export type OaFormStatus = 'draft' | 'published' | 'disabled'

export interface OaForm {
  id: number
  key: string
  name: string
  formVersion: number
  status: OaFormStatus
  category: string
  icon: string
  sort: number
  description: string
  /** E1：模板可见范围（空 = 全员可见） */
  scope?: OaFormScope | null
  flowDefinitionId: number | null
  /** 0.59.5（FB202612150018 #18①）：绑定流程 code（catalog 下发；申请页审批链预览用） */
  flowDefinitionCode?: string | null
  /** 绑定流程名（列表接口给出） */
  flowName?: string | null
  /** 绑定流程定义的版本（列表接口给出） */
  flowVersion?: number | null
  /** 绑定流程同 code 最新启用版本（flowVersion < flowLatestVersion 时可一键绑定最新版） */
  flowLatestVersion?: number | null
  fields: OaField[] | null
  sections?: OaFormSection[] | null
  print?: OaPrintConfig | null
  publishedAt: string
  createTime: string
}

export interface OaCatalogGroup {
  category: string
  forms: OaForm[]
}

/** E1：OA 表单可见范围（部门 id 或名称 / 角色 code / 账号；任一命中即可见） */
export interface OaFormScope {
  depts?: string[]
  roles?: string[]
  users?: string[]
}

export interface OaInstanceItem {
  id: number
  displayNo: string
  formId: number
  formKey: string
  formName: string
  formVersion: number
  category: string
  applicantId: number
  applicantName: string
  status: string
  pendingNames: string
  pendingTasks: { id: number; seq: number; nodeName: string; assigneeId: number; assigneeName: string }[]
  flowInstanceId: number
  score?: number | null
  createTime: string
  finishedAt: string
}

export interface OaInstanceDetail extends OaInstanceItem {
  schema: { fields?: OaField[]; sections?: OaFormSection[]; print?: OaPrintConfig }
  formData: Record<string, unknown>
  /** E1：当前节点字段权限掩码（hidden 字段服务端已剔除） */
  fieldPermissions?: Record<string, 'editable' | 'viewonly' | 'hidden'>
  fieldNodeRequired?: Record<string, boolean>
  fieldMustModify?: Record<string, boolean>
  timeline: TimelineRecord[]
}

export interface OaStatsForm {
  formKey: string
  formName: string
  count: number
}

export interface OaStatsBacklog {
  formKey: string
  formName: string
  instances: number
  pendingTasks: number
}

export interface OaStats {
  total: number
  inFlight: number
  byStatus: Record<string, number>
  byForm: OaStatsForm[]
  avgDurationHours: number
  trend: { month: string; count: number }[]
  backlog?: OaStatsBacklog[]
}

export interface OaFlowDefOption {
  id: number
  code: string
  name: string
  bizType: string
  version?: number
}

/* ---------- Procurement ---------- */

export type PurchaseStatus = 'draft' | 'approving' | 'approved' | 'rejected' | 'voided'

export interface PurchaseRequestItem {
  id?: number
  itemName: string
  spec: string
  unit: string
  quantity: number | string
  estimatePrice?: number | string | null
  remark?: string
}

export interface PurchaseRequest {
  id: number
  requestNo: string
  title: string
  taskId: number | null
  taskNo: string
  taskName: string
  purchaseMethod: string
  budgetAmount: number | string | null
  expectDate: string
  reason: string
  remark: string
  status: PurchaseStatus
  statusText?: string
  flowInstanceId: number | null
  items: PurchaseRequestItem[]
  version?: number | null
  createTime: string
  updateTime: string
}

export interface PurchaseRequestDetail extends PurchaseRequest {
  timeline?: TimelineRecord[]
  contractId?: number | null
  contractNo?: string
  contractStatus?: string
}

export interface PurchaseContract {
  id: number
  contractNo: string
  name: string
  requestId: number | null
  requestNo: string
  supplierId: number
  supplierName: string
  amount: number | string | null
  signDate: string
  startDate: string
  endDate: string
  payCycle: string
  delivery: string
  handlerId: number | null
  handlerName: string
  remark: string
  status: PurchaseStatus
  statusText?: string
  flowInstanceId: number | null
  version?: number | null
  createTime: string
  updateTime: string
}

export interface StockOrderRef {
  id: number
  orderNo: string
  orderType: 'in' | 'out'
  status: string
}

export interface PurchaseContractDetail extends PurchaseContract {
  timeline?: TimelineRecord[]
  stockOrders?: StockOrderRef[]
}

export type StockOrderStatus = 'registered' | 'confirmed'

export interface StockOrderItem {
  id?: number
  /** 存货台账 ast_item.id —— 库存一本账（0.26.0）：为空则确认时被拒 */
  itemId?: number | null
  itemCode?: string
  itemName: string
  spec: string
  unit: string
  quantity: number | string
  price?: number | string | null
  remark?: string
}

export interface StockOrder {
  id: number
  orderNo: string
  orderType: 'in' | 'out'
  orderTypeText?: string
  sourceType?: string
  sourceTypeText?: string
  sourceId?: number | null
  /** sourceType=sample 时后端补挂的来源信息 */
  sampleNo?: string
  sampleName?: string
  vin?: string
  taskId?: number
  taskNo?: string
  taskName?: string
  contractId: number | null
  contractNo: string
  contractName: string
  warehouse: string
  /** 台账仓库 ast_warehouse.id（字典 warehouse 可解析时自动回填） */
  warehouseId?: number | null
  warehouseName?: string
  handlerId: number | null
  handlerName: string
  orderDate: string
  remark: string
  status: StockOrderStatus
  statusText?: string
  items: StockOrderItem[]
  version?: number | null
  createTime: string
  updateTime: string
}

/* ---------- Tender (Phase 2) ---------- */

export type TenderStatus = 'draft' | 'published' | 'evaluating' | 'awarding' | 'awarded' | 'terminated'

export interface TenderProject {
  id: number
  tenderNo: string
  name: string
  requestId: number | null
  requestNo: string
  tenderMethod: string
  budgetAmount: number | string | null
  regDeadline: string
  bidDeadline: string
  openTime: string
  announcement: string
  status: TenderStatus
  statusText?: string
  awardBidId: number | null
  winnerBidId: number | null
  winnerName: string
  winnerAmount: number | string | null
  contractId: number | null
  flowInstanceId: number | null
  version?: number | null
  createTime: string
  updateTime: string
}

export interface TenderRegistration {
  id: number
  partnerUserId: number
  companyName: string
  contactName: string
  contactPhone: string
  qualificationName: string
  hasAttachment: boolean
  status: 'pending' | 'approved' | 'rejected'
  statusText?: string
  reviewName: string
  reviewAt: string
  reviewComment: string
  createTime: string
}

export interface TenderEval {
  id: number
  bidId: number
  evaluatorId: number
  evaluatorName: string
  score: number | string
  comment: string
  recommend: boolean
  createTime: string
}

export interface TenderBid {
  id: number
  partnerUserId: number
  registrationId: number
  companyName: string
  price: number | string
  comment: string
  proposalName: string
  hasProposal: boolean
  submitAt: string
  isWinner: boolean
  evals: TenderEval[]
  avgScore: number | null
}

export interface TenderProjectDetail extends TenderProject {
  registrations: TenderRegistration[]
  bids: TenderBid[]
  timeline?: TimelineRecord[]
  contractNo?: string
  contractStatus?: string
}

export interface PartnerAccount {
  id: number
  username: string
  /** supplier 供应商投标账号 / customer 客户自助账号 */
  accountType?: 'supplier' | 'customer'
  permScope?: string
  companyName: string
  contactName: string
  phone: string
  email: string
  status: 'pending' | 'enabled' | 'rejected' | 'disabled'
  statusText?: string
  customerId: number | null
  customerName?: string
  reviewName: string
  reviewAt: string
  reviewComment: string
  lastLoginAt: string
  createTime: string
}

/* ---------- Portal (Phase 2) ---------- */

export interface PortalPartner {
  id: number
  username: string
  companyName: string
  contactName: string
  phone: string
  email: string
  status: string
  customerId: number | null
  /** B2：customer 客户自助 / supplier 供应商投标 */
  accountType?: string
  /** B2：权限范围（逗号分隔）tender / entrust / staff */
  permScope?: string
}

export interface PortalTender {
  id: number
  tenderNo: string
  name: string
  tenderMethod: string
  budgetAmount: number | string | null
  regDeadline: string
  bidDeadline: string
  openTime: string
  announcement: string
  status: TenderStatus
  winnerName: string
  winnerAmount: number | string | null
  myRegistrationStatus?: string
  myBidId?: number | null
  isWinner?: boolean
}

export interface PortalRegistration {
  id: number
  tenderId: number
  tenderNo: string
  tenderName: string
  tenderStatus?: string
  regDeadline?: string
  bidDeadline?: string
  companyName: string
  contactName: string
  contactPhone: string
  qualificationName: string
  status: 'pending' | 'approved' | 'rejected'
  reviewComment: string
  createTime: string
}

export interface PortalBid {
  id: number
  tenderId: number
  tenderNo: string
  tenderName: string
  tenderStatus?: string
  regDeadline?: string
  bidDeadline?: string
  price: number | string
  comment: string
  proposalName: string
  submitAt: string
  isWinner: boolean
}

export interface PortalTenderDetail extends PortalTender {
  myRegistration: PortalRegistration | null
  myBid: PortalBid | null
}


/* ---------- HR（人事行政） ---------- */

export interface HrTimesheetItem {
  id: number
  userId: number
  userName: string
  workDate: string
  taskId: number
  taskNo: string
  taskName: string
  contractId: number
  contractNo: string
  customerId: number
  customerName: string
  hours: number
  content: string
  remark: string
  status: string // draft / submitted
  submittedAt: string
  createTime: string
  updateTime: string
}

export interface HrContractOption {
  id: number
  contractNo: string
  name: string
  customerName: string
}

export interface HrTaskOption {
  id: number
  taskNo: string
  taskName: string
  contractId: number
  contractNo: string
  customerName: string
}

export interface HrDayData {
  items: HrTimesheetItem[]
  totalHours: number
}

export interface HrWeekDay {
  date: string
  totalHours: number
  count: number
  future: boolean
}

export interface HrWeekSummary {
  weekStart: string
  days: HrWeekDay[]
}

export interface HrStatsRow {
  taskId?: number
  taskNo?: string
  taskName?: string
  contractId?: number
  contractNo?: string
  customerName?: string
  userId?: number
  userName?: string
  deptName?: string
  totalHours: number
  entryCount: number
  userCount?: number
  taskCount?: number
  dayCount?: number
}

export interface HrStatsResult {
  dimension: string
  rows: HrStatsRow[]
  grandTotalHours: number
}

export interface HrStatsOption {
  id: number
  label: string
  deptName?: string
  contractNo?: string
}

// ---------------- 销售系统（AI 报价） ----------------

export interface QuoteItemColumnConf {
  key: string
  label: string
  visible: boolean
}

export interface QuoteTemplateLayout {
  headerHtml: string
  introHtml: string
  termsHtml: string
  footerHtml: string
  validDays: number
  itemColumns: QuoteItemColumnConf[]
}

export interface QuoteTemplate {
  id: number
  key: string
  name: string
  status: string
  tplVersion: number
  layout: QuoteTemplateLayout
  sort: number
  publishedAt: string
  createTime: string
  updateTime: string
}

export interface QuotationItem {
  id?: number
  seq?: number
  name: string
  spec: string
  unit: string
  qty: number
  unitPrice: number
  amount: number
  remark: string
}

export interface Quotation {
  id: number
  quoteNo: string
  title: string
  customerId: number
  customerName: string
  contactName: string
  contactPhone: string
  contactEmail: string
  templateId: number | null
  tplVersion: number
  requirement: string
  introHtml: string
  termsHtml: string
  totalAmount: number
  taxRate: number
  currency: string
  validUntil: string
  status: string
  aiMeta: string
  autoSend: boolean
  sentAt: string
  sentChannel: string
  sentTo: string
  feedbackNote: string
  flowInstanceId: number | null
  contractId: number | null
  createTime: string
  updateTime: string
  items?: QuotationItem[]
  layout?: QuoteTemplateLayout
  timeline?: TimelineRecord[]
  sendLogs?: QuoteSendLog[]
}

export interface QuoteSendLog {
  id: number
  channel: string
  recipient: string
  result: string
  detail: string
  senderName: string
  sentAt: string
}

export interface AiGenerateResult {
  source: 'ai' | 'template' | 'history'
  fallbackReason: string
  title: string
  introHtml: string
  termsHtml: string
  items: QuotationItem[]
  aiMeta: string
}

export interface QuotationPayload {
  title: string
  customerId: number | undefined
  contactName: string
  contactPhone: string
  contactEmail: string
  templateId?: number | null
  requirement: string
  introHtml: string
  termsHtml: string
  taxRate: number
  validUntil: string | null
  autoSend: boolean
  aiMeta: string
  items: Partial<QuotationItem>[]
}


// ---------------- AI 中心 ----------------

export type AiFeatureKey =
  | 'quote'
  | 'contract_ocr'
  | 'task_photo'
  | 'report_summary'
  | 'approval_assist'
  | 'contract_risk'
  | 'report_assist'
  | 'nl_query'
  | 'hr_prefill'
  | 'oa_prefill'
  | 'flow_route'
  | 'flow_anomaly'
  | 'tender_assist'
  | 'sample_ocr'
  | 'invoice_ocr'
  | 'price_ref'
  | 'assistant'
  | 'daily_digest'
  | 'knowledge'
export type AiUsageStatus = 'success' | 'error' | 'fallback'

export interface AiUsageRow {
  id: number
  userName: string
  feature: string
  model: string
  promptTokens: number
  completionTokens: number
  totalTokens: number
  cost: number | null
  masking: string
  durationMs: number
  status: AiUsageStatus
  error: string
  bizType: string
  bizId: number | null
  createTime: string
}

export interface AiUsageStats {
  days: number
  cards: {
    totalCalls: number
    successCalls: number
    errorCalls: number
    fallbackCalls: number
    totalTokens: number
    totalCost: number
    successRate: number
    activeUsers: number
    avgDurationMs: number
  }
  trend: { date: string; calls: number; tokens: number }[]
  byFeature: { feature: string; calls: number; tokens: number }[]
  byUser: { userName: string; calls: number; tokens: number }[]
  byModel: { model: string; calls: number; tokens: number; cost: number }[]
}

export type AiMaskingLevel = 'off' | 'standard' | 'strict'

export interface AiModelPrice {
  model: string
  input: number
  output: number
}

export interface AiPromptInfo {
  key: string
  feature: string
  name: string
  version: string
  systemPreview: string
}

export interface AiCenterSettings {
  enabled: boolean
  features: Record<AiFeatureKey, boolean>
  quota: {
    userDailyCalls: number
    userDailyTokens: number
    globalDailyTokens: number
  }
  masking: AiMaskingLevel
  modelPrices: AiModelPrice[]
}

export interface AiCapabilities {
  enabled: boolean
  visionModel: string
  features: Record<AiFeatureKey, boolean>
}

export interface ContractParseResult {
  fields: {
    name: string
    customerName: string
    amount: number
    startDate: string
    endDate: string
    payCycle: string
    delivery: string
    sealType: string
    paymentOrg: string
    contactPerson: string
    contactPhone: string
    remark: string
  }
  customerCandidates: { id: number; name: string }[]
  source: string
}

// ---------------- AI 审批助手 / 合同风险审查 ----------------

export interface ApprovalAssistRisk {
  level: 'high' | 'mid' | 'low'
  text: string
}

export interface ApprovalAssistResult {
  summary: string
  highlights: string[]
  risks: ApprovalAssistRisk[]
  opinion: string
  customerHistory?: {
    customerName: string
    contractCount: number
    avgAmount: number | null
    thisAmount: number
    deviationPercent: number | null
    recentSimilarCount: number
    paidTotal?: number
  }
}

export interface ContractRiskItem {
  level: 'high' | 'mid' | 'low'
  clause: string
  issue: string
  suggestion: string
}

export interface ContractRiskResult {
  risks: ContractRiskItem[]
  missingClauses: string[]
  summary: string
  withText: boolean
}

export interface TaskProgressLogItem {
  id: number
  percent: number
  note: string
  imagePath: string
  source: 'ai' | 'manual'
  operatorName: string
  createTime: string
}

export interface TaskProgressAiDraft {
  percent: number
  note: string
  imagePath: string
}

export interface ReportSummaryDraft {
  summary: string
  source: string
}

// ---------------- AI 报告全文辅助 / 自然语言问数 ----------------

export type ReportAssistKind = 'conclusion' | 'proofread' | 'completeness'

export interface ReportAssistIssue {
  position: string
  original: string
  suggestion: string
}

export interface ReportAssistCheckItem {
  key: string
  ok: boolean
  detail: string
}

export interface ReportAssistResult {
  kind: ReportAssistKind
  conclusion?: string
  issues?: ReportAssistIssue[]
  items?: ReportAssistCheckItem[]
}

export interface NlQueryContext {
  domain?: string
  timeFrom?: string
  timeTo?: string
}

export interface NlQueryAnswer {
  domain: string
  domainLabel: string
  text: string
  rows: { label: string; value: string | number }[]
  link: string
  timeRange: { from: string; to: string }
  criteria: string
}

// ---------------- AI-4：OCR / 价格参考 / 助手 / 摘要 / 知识库 ----------------

export interface SampleOcrResult {
  name: string
  model: string
  vin: string
  vehicleType: string
  sampleDate: string
  source: string
}

export interface InvoiceOcrResult {
  fields: {
    invoiceNo: string
    amount: number
    taxRate: number | null
    buyer: string
    seller: string
    invoiceDate: string
  }
  amountCheck: {
    settlementAmount: number | null
    matches: boolean | null
    diff: number | null
  }
  source: string
}

export interface PriceReferenceResult {
  itemName: string
  stats: {
    count: number
    avg: number | null
    min: number | null
    max: number | null
    latestPrice: number | null
    latestAt: string
  }
  deviationPercent: number | null
  comment: string
}

export type AssistantReplyType = 'query' | 'navigate' | 'guide'

export interface AssistantReply {
  type: AssistantReplyType
  text: string
  path: string
  menuName: string
  data: NlQueryAnswer | null
  sources: { id: number; title: string; category: string }[]
  entries?: KnowledgeEntry[]
  degraded?: boolean
}

export interface DailyDigestResult {
  summary: string
  highlights: string[]
  degraded: boolean
  todos: {
    date: string
    approvalCount: number
    approvals: { title: string; node: string }[]
    overdueTasks: { title: string; dueDate: string }[]
    dueSoonTasks: { title: string; dueDate: string }[]
  }
}

export interface KnowledgeEntry {
  id: number
  title: string
  category: string
  content: string
  excerpt: string
  attachmentName: string
  hasAttachment: boolean
  createTime: string
  updateTime: string
  visibility?: string
  visibleRoles?: string
}

export interface KnowledgeAskResult {
  answer: string
  sources: { id: number; title: string; category: string }[]
  entries: KnowledgeEntry[]
  degraded: boolean
}

/* ---------- 库存与资产（asset 域） ---------- */

/** 通用基类：所有 ast_* 单据共有。 */
export interface AssetBase {
  id: number
  version: number | null
  createTime?: string
  updateTime?: string
}

export interface AssetWarehouse extends AssetBase {
  code: string
  name: string
  deptId?: number | null
  deptName: string
  address: string
  managerId?: number | null
  managerName: string
  capacity?: number | null
  locationCount: number
  qtyOnHand: number
  stockAmount: number
  phone: string
  remark: string
  status: string
  statusText: string
}

export interface AssetLocation extends AssetBase {
  warehouseId: number | null
  code: string
  name: string
  area: string
  capacity: number | null
  used: number
  qtyOnHand: number
  remark: string
  status: string
  statusText: string
}

export interface AssetLocationOption {
  id: number
  warehouseId: number
  warehouseName: string
  code: string
  name: string
  area: string
}

export interface AssetWarehouseStats {
  warehouseCount: number
  locationCount: number
  batchCount: number
  stockAmount: number
  stockMap: Record<string, number>
}

export interface AssetItem extends AssetBase {
  code: string
  name: string
  spec: string
  unit: string
  category: string
  categoryText: string
  unitPrice: number | null
  safetyStock: number
  maxStock: number
  defaultWarehouseId?: number | null
  defaultLocationId?: number | null
  supplierId?: number | null
  supplierName: string
  manufacturer: string
  deptId?: number | null
  deptName: string
  qtyOnHand: number
  lowStock: boolean
  /** 呆滞预警阈值（天，0=不预警） */
  stagnantDays: number
  /** 最近一次出入库距今天数 */
  idleDays: number
  /** 最近一次出入库时间 */
  lastMoveAt: string
  /** 呆滞分级 normal / slow / stagnant / dead */
  stagnantLevel: string
  stagnantLevelText: string
  /** 是否构成呆滞（有库存且超过阈值） */
  stagnant: boolean
  /** 呆滞金额（在库数量 × 单价） */
  stagnantAmount: number
  /** 任一预警命中（低库存或呆滞） */
  warning: boolean
  remark: string
  status: string
  statusText: string
}

export interface AssetItemOption {
  id: number
  code: string
  name: string
  spec: string
  unit: string
  unitPrice: number
  /** 现存数量（0.58.1 起 `/asset/items/all` 下发；盘点账面数回显用） */
  onHand?: number
  /** 最近一次有价入库单价（出库单带出用；无入库价为 null/缺省） */
  lastInPrice?: number | null
}

export interface AssetPurchaseOrderItem {
  id?: number
  itemId?: number | null
  itemCode: string
  itemName: string
  spec: string
  unit: string
  quantity: number
  price: number | null
  remark: string
}

export interface AssetPurchaseOrder extends AssetBase {
  orderNo: string
  title: string
  /** 关联采购合同 pur_contract.id（采购双线合一，0.26.0） */
  contractId?: number | null
  contractNo?: string
  contractName?: string
  supplierId: number | null
  supplierName: string
  deptId?: number | null
  deptName: string
  orderDate?: string | null
  arriveDate?: string | null
  totalAmount: number | null
  handlerId?: number | null
  handlerName: string
  remark: string
  status: string
  statusText: string
  items: AssetPurchaseOrderItem[]
}

export interface AssetReceiptItem {
  id?: number
  itemId?: number | null
  itemCode: string
  itemName: string
  spec: string
  unit: string
  quantity: number
  qualifiedQty: number
  locationId?: number | null
  locationCode: string
  price: number | null
  remark: string
}

export interface AssetReceipt extends AssetBase {
  receiptNo: string
  orderId?: number | null
  orderNo: string
  warehouseId?: number | null
  warehouseName: string
  supplierId?: number | null
  supplierName: string
  arriveDate?: string | null
  totalQty: number
  qualifiedQty: number
  inspectorId?: number | null
  inspectorName: string
  remark: string
  status: string
  statusText: string
  items: AssetReceiptItem[]
}

export interface AssetLedger extends AssetBase {
  direction: string
  directionText: string
  itemId?: number | null
  itemCode: string
  itemName: string
  unit: string
  warehouseId?: number | null
  warehouseName: string
  locationId?: number | null
  locationCode: string
  quantity: number
  unitPrice: number | null
  amount: number
  reason: string
  reasonText: string
  bizType: string
  bizId?: number | null
  bizNo: string
  operatorId?: number | null
  operatorName: string
  deptId?: number | null
  deptName: string
  happenAt?: string | null
  remark: string
  editable: boolean
}

export interface AssetStockCountItem {
  id?: number
  itemId?: number | null
  itemCode: string
  itemName: string
  unit: string
  locationId?: number | null
  locationCode: string
  bookQty: number
  actualQty: number
  diffQty: number
  price: number | null
  diffAmount: number
  reason: string
}

export interface AssetStockCount extends AssetBase {
  countNo: string
  warehouseId?: number | null
  warehouseName: string
  countDate?: string | null
  totalQty: number
  diffCount: number
  operatorId?: number | null
  operatorName: string
  remark: string
  status: string
  statusText: string
  items: AssetStockCountItem[]
}

export interface AssetPrototype extends AssetBase {
  code: string
  name: string
  kind: string
  kindText: string
  model: string
  vin: string
  deptId?: number | null
  deptName: string
  locationId?: number | null
  locationName: string
  purchaseDate?: string | null
  value: number | null
  remark: string
  status: string
  statusText: string
}

export interface AssetPrototypeOption {
  id: number
  code: string
  name: string
  model: string
  status: string
}

export interface AssetPrototypeLoan extends AssetBase {
  loanNo: string
  prototypeId: number | null
  prototypeCode: string
  prototypeName: string
  borrowerId?: number | null
  borrowerName: string
  deptId?: number | null
  deptName: string
  loanDate?: string | null
  dueDate?: string | null
  returnDate?: string | null
  purpose: string
  handlerId?: number | null
  handlerName: string
  remark: string
  status: string
  statusText: string
}

export interface AssetFixedAsset extends AssetBase {
  assetNo: string
  name: string
  category: string
  categoryText: string
  model: string
  spec: string
  deptId?: number | null
  deptName: string
  custodianId?: number | null
  custodianName: string
  location: string
  purchaseDate?: string | null
  originalValue: number | null
  salvageRate: number
  usefulLifeMonths: number
  accumDepreciation: number
  netValue: number
  remark: string
  status: string
  statusText: string
}

export interface AssetDepreciation extends AssetBase {
  assetId: number
  assetNo: string
  assetName: string
  period: string
  amount: number
  accumAmount: number
  netValue: number
  method: string
  methodText: string
  operatorId?: number | null
  operatorName: string
  happenAt?: string | null
  remark: string
}

export interface AssetDisposal extends AssetBase {
  disposalNo: string
  /** 处置对象源：asset=固定资产 / equipment=设备台账（0.59.1，FB202612160003 #21①） */
  assetKind?: string
  assetId: number | null
  assetNo: string
  assetName: string
  disposalType: string
  disposalTypeText: string
  applyDate?: string | null
  originalValue: number | null
  netValue: number | null
  disposalAmount: number | null
  reason: string
  handlerId?: number | null
  handlerName: string
  approverId?: number | null
  approverName: string
  approveAt?: string | null
  remark: string
  status: string
  statusText: string
}

export interface AssetTool extends AssetBase {
  toolNo: string
  name: string
  spec: string
  model: string
  category: string
  categoryText: string
  unit: string
  warehouseId?: number | null
  warehouseName: string
  deptId?: number | null
  deptName: string
  purchaseDate?: string | null
  value: number | null
  remark: string
  status: string
  statusText: string
}

export interface AssetToolOption {
  id: number
  toolNo: string
  name: string
  spec: string
  status: string
}

export interface AssetToolLoan extends AssetBase {
  loanNo: string
  targetType?: string
  instrumentId?: number | null
  taskId?: number | null
  taskNo?: string
  projectId?: number | null
  projectNo?: string
  planId?: number | null
  returnCondition?: string
  toolId: number | null
  toolNo: string
  toolName: string
  borrowerId?: number | null
  borrowerName: string
  deptId?: number | null
  deptName: string
  loanDate?: string | null
  dueDate?: string | null
  returnDate?: string | null
  purpose: string
  remark: string
  status: string
  statusText: string
}

/* ---------------- B4 物料清单（BOM）与呆滞预警 ---------------- */

export interface AssetBomLine {
  id: number
  bomId: number
  itemId?: number | null
  itemCode: string
  itemName: string
  spec: string
  unit: string
  /** 单位用量（每 1 个父件） */
  qty: number
  /** 损耗率 % */
  lossRate: number
  /** 理论用量 = qty × (1 + 损耗率) */
  requiredQty: number
  /** 位号 */
  refDesignator: string
  /** 装配位置 / 工序 */
  position: string
  remark: string
}

export interface AssetBom {
  id: number
  bomNo: string
  parentItemId: number
  parentItemCode: string
  parentItemName: string
  parentSpec: string
  /** BOM 版本号（如 V1.0） */
  version: string
  /** draft / effective / obsolete */
  status: string
  statusText: string
  effectiveDate?: string | null
  lineCount: number
  remark: string
  /** 乐观锁版本号 */
  lockVersion: number
  createTime?: string
  updateTime?: string
  lines?: AssetBomLine[]
}

/** BOM 多级展开节点 */
export interface AssetBomNode {
  itemId?: number | null
  itemCode: string
  itemName: string
  spec: string
  unit: string
  qty: number
  lossRate: number
  requiredQty: number
  refDesignator: string
  position: string
  level: number
  children: AssetBomNode[]
}

export interface AssetBomExplode {
  bomId: number
  bomNo: string
  parentItemName: string
  version: string
  tree: AssetBomNode[]
}

/** BOM 用量对比行：理论需求 vs 实际领用 */
export interface AssetBomUsageLine {
  itemId?: number | null
  itemCode: string
  itemName: string
  spec: string
  unit: string
  unitQty: number
  lossRate: number
  requiredQty: number
  actualOutQty: number
  diffQty: number
  refDesignator: string
  position: string
}

export interface AssetBomUsage {
  bomId: number
  bomNo: string
  parentItemName: string
  parentQty: number
  lines: AssetBomUsageLine[]
}

/** 存货作为子件被引用的 BOM 行 */
export interface AssetBomRefChild {
  bomId: number
  bomNo: string
  parentItemName: string
  version: string
  status: string
  qty: number
  lossRate: number
  requiredQty: number
  position: string
}

/** 存货的 BOM 关联反查 */
export interface AssetItemBomRefs {
  itemId: number
  itemCode: string
  itemName: string
  asParent: AssetBom[]
  asChild: AssetBomRefChild[]
}

export interface AssetBomLineInput {
  itemId?: number | null
  itemCode?: string
  itemName: string
  spec?: string
  unit?: string
  qty: number
  lossRate?: number
  refDesignator?: string
  position?: string
  remark?: string
}

export interface AssetBomInput {
  parentItemId: number
  bomVersion: string
  effectiveDate?: string | null
  remark?: string
  lines: AssetBomLineInput[]
  version?: number | null
}

/* ---------------- B2 客户自助体系：在线委托 / 客户方人员 / 客户自助账号 ---------------- */

export interface TaskEntrustItem {
  id: number
  itemCode: string
  name: string
  std: string
  qty: number | null
  needReport: boolean
  reportType: string
  remark: string
}

/** 在线委托创建入参（后端 CamelModel，字段名 snake_case 可直接提交） */
export interface TaskEntrustItemInput {
  id?: number
  item_code?: string
  name?: string
  std?: string
  qty?: number
  need_report?: number
  report_type?: string
  remark?: string
}

export interface TaskEntrustCreate {
  title: string
  entrust_type?: string
  contract_id?: number | null
  requirement?: string
  sample_desc?: string
  plan_start_date?: string | null
  plan_end_date?: string | null
  priority?: string
  amount?: number | null
  remark?: string
  items?: TaskEntrustItemInput[]
}

export interface TaskEntrust {
  id: number
  entrustNo: string
  title: string
  entrustType: string
  entrustTypeLabel: string
  contractId: number | null
  contractNo: string
  customerId: number | null
  customerName: string
  bizBlock: string
  source: string
  sourceText: string
  applicantType: string
  applicantId: number | null
  applicantName: string
  applicantPhone: string
  requirement: string
  sampleDesc: string
  planStartDate: string
  planEndDate: string
  priority: string
  amount: number | null
  status: string
  statusText: string
  handlerId: number | null
  handlerName: string
  bizOwnerId: number | null
  bizOwnerName: string
  reviewBy: number | null
  reviewName: string
  reviewAt: string
  reviewComment: string
  taskId: number | null
  taskNo: string
  remark: string
  itemCount: number
  items?: TaskEntrustItem[]
  version?: number
  createTime: string
  updateTime: string
}

export interface PartnerStaff {
  id: number
  customerId: number | null
  customerName: string
  name: string
  gender: string
  idNo: string
  position: string
  phone: string
  email: string
  plateNo: string
  company: string
  staffType: string
  staffTypeLabel: string
  visitPurpose: string
  planVisitDate: string
  ndaSigned: boolean
  visitPerm: string
  source: string
  sourceText: string
  applicantName: string
  status: string
  statusText: string
  reviewBy: number | null
  reviewName: string
  reviewAt: string
  reviewComment: string
  bizOwnerId: number | null
  bizOwnerName: string
  remark: string
  createTime: string
  updateTime: string
}

export interface CustomerAccount {
  id: number
  username: string
  companyName: string
  contactName: string
  phone: string
  email: string
  status: string
  accountType: string
  permScope: string
  permScopeList: string[]
  customerId: number | null
  managerId: number | null
  managerName: string
  staffLimit: number | null
  reviewBy: number | null
  reviewName: string
  reviewAt: string
  reviewComment: string
  lastLoginAt: string
  createTime: string
}

export interface PortalContract {
  id: number
  contractNo: string
  name: string
  contractType: string
  amount: number | null
  startDate: string
  endDate: string
}

export interface PortalEntrust {
  id: number
  entrustNo: string
  title: string
  entrustType: string
  contractId: number | null
  contractNo: string
  customerName: string
  requirement: string
  sampleDesc: string
  planStartDate: string
  planEndDate: string
  priority: string
  status: string
  statusText: string
  reviewComment: string
  taskNo: string
  itemCount: number
  createTime: string
}

export interface PortalStaff {
  id: number
  customerName: string
  name: string
  gender: string
  position: string
  phone: string
  email: string
  plateNo: string
  company: string
  staffType: string
  visitPurpose: string
  planVisitDate: string
  ndaSigned: boolean
  status: string
  statusText: string
  reviewComment: string
  createTime: string
}

/* ---------------- F6 对外门户扩展 ---------------- */

/** 门户站点信息（GET /portal/branding，公开） */
export interface PortalBranding {
  siteName: string
  companyName: string
  phone: string
  email: string
  address: string
  icp: string
  notice: string
}

/** 被访人候选项（公开，只含姓名/部门，不含手机号邮箱） */
export interface PortalHostOption {
  id: number
  name: string
  deptName: string
  employeeNo: string
}

/** 可申请访客区域（公开） */
export interface PortalZoneOption {
  id: number
  name: string
  zoneType: string
  zoneTypeText: string
  securityLevel: number
  needNda: boolean
  needExtraApproval: boolean
  needEscort: boolean
}

export type PortalVisitStatus =
  | 'pending'
  | 'approving'
  | 'approved'
  | 'rejected'
  | 'visiting'
  | 'left'
  | 'overdue'
  | 'cancelled'

/** 门户访客预约 */
export interface PortalVisit {
  id: number
  visitNo: string
  visitorName: string
  visitorCompany: string
  phone: string
  hostUserId: number | null
  hostName: string
  hostDeptName: string
  purpose: string
  zoneNames: string[]
  planStart: string
  planEnd: string
  status: PortalVisitStatus
  statusText: string
  credentialNo: string
  credentialCode: string
  credentialExpireAt: string
  flowInstanceId: number | null
  remark: string
  createTime: string
}

/** 访客预约审批时间线 */
export interface PortalVisitTimeline {
  action: string
  nodeName: string
  operatorName: string
  comment: string
  at: string
}

export interface PortalVisitDetail extends PortalVisit {
  timeline: PortalVisitTimeline[]
}

/** 进度看板阶段（委托 / 任务 / 结算 / 开票 / 回款） */
export interface PortalProgressStage {
  stage: 'entrust' | 'task' | 'settlement' | 'invoice' | 'payment'
  stageText: string
  refNo: string
  title: string
  status: string
  statusText: string
  amount?: number | null
  progress?: number
  reportCount?: number
  updatedAt: string
}

export interface PortalProgressSummary {
  entrustCount: number
  taskCount: number
  settledAmount: number
  invoicedAmount: number
  paidAmount: number
}

export interface PortalProgress {
  stages: PortalProgressStage[]
  summary: PortalProgressSummary
}

/** 可查阅的正式报告（仅已签章） */
export interface PortalReport {
  id: number
  reportNo: string
  fileName: string
  status: string
  statusText: string
  taskId: number | null
  sealedAt: string
  createTime: string
}

export interface PortalBillingInvoice {
  invoiceNo: string
  amount: number | null
  status: string
  statusText: string
  invoiceDate: string
}

export interface PortalBillingPayment {
  paymentNo: string
  amount: number | null
  status: string
  statusText: string
  paidAt: string
}

export interface PortalBillingItem {
  settlementId: number
  settlementNo: string
  taskNo: string
  amount: number | null
  invoiceableAmount: number | null
  status: string
  statusText: string
  invoices: PortalBillingInvoice[]
  payments: PortalBillingPayment[]
  settledAmount: number
  paidAmount: number
  createTime: string
}

export interface PortalBillingSummary {
  totalAmount: number
  invoicedAmount: number
  paidAmount: number
  pendingAmount: number
}

export interface PortalBilling {
  items: PortalBillingItem[]
  summary: PortalBillingSummary
}

/** 样品 / 样车交接单 */
export interface PortalHandover {
  id: number
  handoverNo: string
  sampleNo: string
  sampleName: string
  sampleType: string
  qty: number
  handoverUserName: string
  receiveUserName: string
  handoverAt: string
  status: string
  statusText: string
  visitId: number | null
}


/* ---------------- 访客与安全（B3） ---------------- */

export interface VisitorZone {
  id: number
  code: string
  name: string
  zoneType: string
  zoneTypeText?: string
  securityLevel: number
  needExtraApproval: boolean
  needEscort: boolean
  needNda: boolean
  needDualPerson: boolean
  cameraControl: boolean
  deviceBinding?: string
  capacity: number
  status: string
  remark?: string
  createTime?: string
}

export interface VisitorZoneInput {
  code: string
  name: string
  zone_type?: string
  security_level?: number
  need_extra_approval?: boolean
  need_escort?: boolean
  need_nda?: boolean
  need_dual_person?: boolean
  camera_control?: boolean
  device_binding?: string
  capacity?: number
  status?: string
  remark?: string
}

export interface VisitorApprovalRecord {
  id: number
  level: string
  levelText?: string
  approverName: string
  action: string
  comment: string
  decidedAt: string
}

export interface VisitorVisit {
  id: number
  visitNo: string
  visitorName: string
  visitorCompany: string
  visitorType: string
  visitorTypeText?: string
  idNo: string
  phone: string
  plateNo: string
  hostUserId: number | null
  hostName: string
  hostDeptId: number | null
  hostDeptName: string
  purpose: string
  source: string
  sourceText?: string
  zoneIds: string
  zoneNames: string
  escortNames: string
  planStart: string
  planEnd: string
  checkinAt: string
  checkoutAt: string
  status: string
  statusText?: string
  requiredLevels: string
  approvedLevels: string
  ndaId: number | null
  credentialId: number | null
  credentialNo: string
  /** 门岗手续（0.85.0）：证件 / 手机寄存与访客卡 */
  idDeposit?: boolean
  idDepositedAt?: string
  phoneDeposit?: boolean
  phoneDepositedAt?: string
  cardNo?: string
  cardIssuedAt?: string
  cardReturnedAt?: string
  staffId: number | null
  customerId: number | null
  customerName: string
  remark: string
  version?: number
  createTime: string
  updateTime: string
  approvals?: VisitorApprovalRecord[]
  handovers?: {
    id: number
    handoverNo: string
    sampleNo: string
    sampleName: string
    handoverUserName: string
    receiveUserName: string
    handoverAt: string
  }[]
  /** 0.79.0 列表查看统一：详情抽屉 Tab 陈列的四组关联数据（凭证不下发 code 载荷） */
  ndas?: {
    id: number
    ndaNo: string
    title: string
    visitorName: string
    signedAt: string
    status: string
  }[]
  credentials?: {
    id: number
    credentialNo: string
    credentialType: string
    credentialTypeText: string
    validFrom: string
    validTo: string
    usedCount: number
    status: string
  }[]
  accessLogs?: {
    id: number
    eventType: string
    zoneName: string
    result: string
    happenedAt: string
  }[]
  alerts?: {
    id: number
    alertType: string
    alertTypeText: string
    level: string
    message: string
    occurredAt: string
    status: string
  }[]
}

export interface VisitorVisitInput {
  visitor_name: string
  visitor_company?: string
  visitor_type?: string
  id_no?: string
  phone?: string
  plate_no?: string
  host_user_id?: number | null
  host_name?: string
  host_dept_id?: number | null
  host_dept_name?: string
  purpose?: string
  source?: string
  zone_ids?: string
  escort_names?: string
  plan_start?: string | null
  plan_end?: string | null
  staff_id?: number | null
  customer_id?: number | null
  customer_name?: string
  remark?: string
}

export interface VisitorCredential {
  id: number
  credentialNo: string
  visitId: number | null
  visitorName: string
  credentialType: string
  credentialTypeText?: string
  zoneIds: string
  zoneNames: string
  validFrom: string
  validTo: string
  status: string
  code: string
  usedAt: string
  usedCount: number
  createTime: string
}

export interface VisitorAccessLog {
  id: number
  visitId: number | null
  credentialNo: string
  visitorName: string
  zoneId: number | null
  zoneName: string
  direction: string
  eventType: string
  method: string
  result: string
  deviceId: string
  operatorName: string
  happenedAt: string
  detail: string
}

export interface VisitorAccessLogSummary {
  days: number
  since: string
  total: number
  denied: number
  byDay: Record<string, number>
  byEvent: Record<string, number>
}

export interface VisitorNda {
  id: number
  ndaNo: string
  title: string
  template: string
  visitorName: string
  visitorCompany: string
  signerTitle: string
  idNo: string
  signedAt: string
  evidenceHash: string
  validFrom: string
  validTo: string
  status: string
  visitId: number | null
  staffId: number | null
  remark: string
  createTime: string
}

export interface VisitorBlacklist {
  id: number
  visitorName: string
  idNo: string
  phone: string
  company: string
  reason: string
  effectiveFrom: string
  effectiveTo: string
  source: string
  status: string
  remark: string
  createTime: string
}

export interface VisitorHandover {
  id: number
  handoverNo: string
  visitId: number | null
  sampleNo: string
  sampleName: string
  barcode: string
  sampleType: string
  qty: number
  handoverUserName: string
  receiveUserName: string
  handoverAt: string
  /** 单向关联的样件台账（ast_prototype）；按编号/条码匹配不到时为空 */
  prototypeId?: number | null
  prototypeCode?: string
  status: string
  remark: string
}

export interface VisitorAlert {
  id: number
  visitId: number | null
  alertType: string
  alertTypeText?: string
  level: string
  zoneId: number | null
  zoneName: string
  message: string
  occurredAt: string
  status: string
  handledByName: string
  handledAt: string
  handleRemark: string
}

export interface VisitorStats {
  visiting: number
  pending: number
  approved: number
  todayCheckins: number
  openAlerts: number
}

/** ---------------- B5 生产排程 ---------------- */

/** 排程方案：prd_plan */
export interface ProdPlan {
  id: number
  planNo: string
  name: string
  planDate: string
  status: 'draft' | 'published' | 'confirmed' | 'cancelled'
  statusText?: string
  autoGenerated: boolean
  taskCount: number
  conflictCount: number
  scheduleCount: number
  generatedByName: string
  publishedAt: string
  remark: string
  version: number
  createTime: string
  updateTime: string
  basePlanId?: number | null
  revisionNo?: number
  changeReason?: string
  dirtyFlag?: number
  schedules?: ProdSchedule[]
}

/** 排程行：prd_schedule */
export interface ProdSchedule {
  id: number
  scheduleNo: string
  planId: number | null
  planNo: string
  taskId: number | null
  taskNo: string
  taskName: string
  projectId: number | null
  projectNo: string
  resourceType: 'equipment' | 'person' | 'vehicle' | 'material'
  resourceTypeText?: string
  resourceId: number | null
  resourceCode: string
  resourceName: string
  quantity: number
  unit: string
  planStart: string
  planEnd: string
  durationHours: number
  priority: number
  seq: number
  status: 'scheduled' | 'published' | 'confirmed' | 'done' | 'conflict' | 'cancelled'
  statusText?: string
  source: 'auto' | 'manual'
  conflictReason: string
  remark: string
  version: number
  createTime: string
  updateTime: string
}

/** 资源占用窗口（GET /production/resources/occupancy） */
export interface ResourceOccupancy {
  resourceType: string
  resourceTypeText?: string
  resourceId: number | null
  resourceName: string
  resourceCode: string
  occupiedHours: number
  taskCount: number
  windows: {
    scheduleId: number
    scheduleNo: string
    taskId: number | null
    taskNo: string
    taskName: string
    planStart: string
    planEnd: string
    status: string
    statusText?: string
  }[]
}

/** ---------------- B5 项目与甘特 ---------------- */

/** 项目：prj_project */
export interface Project {
  id: number
  projectNo: string
  name: string
  customerId: number | null
  customerName: string
  contractId: number | null
  contractNo: string
  managerId: number | null
  managerName: string
  deptId: number | null
  deptName: string
  startDate: string
  endDate: string
  status: 'draft' | 'approving' | 'planning' | 'executing' | 'accepting' | 'closed' | 'cancelled' | 'rejected'
  statusText?: string
  progress: number
  budgetAmount: number
  actualAmount: number
  description: string
  remark: string
  taskCount: number
  /** —— 模型中心扩列（0.34.0 建表，0.51.0 起下发）—— */
  secrecyLevel: string
  projectType: string
  budgetManHour: number
  budgetCncHour: number
  currentRevision: string
  version: number
  createTime: string
  updateTime: string
}

/* ---------------- 模型中心·项目中心（0.51.0） ---------------- */

export interface ProjectWorkspaceContract {
  id: number
  contractNo: string
  name: string
  customerName: string
  amount: number | null
  startDate: string
  endDate: string
  status: string
  /** 跳合同详情（模型中心只读引用，不双写） */
  link: string
}

export interface ProjectWbsBrief {
  id: number
  taskId: number | null
  wbsCode: string
  name: string
  ownerId: number | null
  ownerName: string
  startDate: string
  endDate: string
  progress: number
  status: string
  isCritical: boolean
  milestone: boolean
  /** 里程碑（0.55.0）：实际完成日期与完成状态（ahead 超前 / on_time 按期 / delayed 延期） */
  actualDate?: string
  completionStatus?: 'ahead' | 'on_time' | 'delayed'
  daysToDue?: number | null
}

/** 工时日报行（0.55.0）：按 WBS 工序自动汇总流转与工时 */
export interface ProjectWorklogRow {
  id: number
  wbsCode: string
  name: string
  ownerId: number | null
  ownerName: string
  status: string
  source: string
  inserted: boolean
  plannedStart: string
  plannedEnd: string
  actualStart: string
  actualEnd: string
  manHours: number
  cncHours: number
  totalHours: number
  submitterName: string
  suggestedManHours: number
  suggestedCncHours: number
  rollbackCount: number
  changeCount: number
}

/** WBS 工序更新履历（0.55.0） */
export interface ProjectTaskChangeLog {
  id: number
  projectTaskId: number
  projectId: number
  wbsCode: string
  action: string
  fieldName: string
  oldValue: string
  newValue: string
  summary: string
  operatorId: number | null
  operatorName: string
  createTime: string
}

export interface ProjectWorkspace {
  projectId: number
  projectNo: string
  name: string
  contract: ProjectWorkspaceContract | null
  summary: {
    status: string
    quoteCount: number
    wbsCount: number
    milestoneCount: number
    milestoneDelayed: number
    reviewRounds: number
    openReviewItems: number
    criticalCount: number
  }
  progress: {
    total: number
    updatedToday: number
    notUpdatedToday: number
    notUpdatedRows: ProjectWbsBrief[]
    lastUpdatedAt: string
    lastUpdatedBy: string
  }
  currentWbs: ProjectWbsBrief | null
  milestones: ProjectWbsBrief[]
  worklogs: ProjectWorklogRow[]
}

export interface OpsBoardProjectRow {
  id: number
  projectNo: string
  name: string
  customerName: string
  status: string
  managerName: string
  progress: number
  endDate: string
  currentWbs: ProjectWbsBrief | null
  alerts: { overdueWbs: number; criticalWbs: number; pendingAccept: number }
}

export interface OpsBoardWbsRow extends ProjectWbsBrief {
  projectId: number
  projectNo: string
  projectName: string
  overdueDays?: number
}

export interface OpsBoardOwnerRow {
  ownerName: string
  projects: number
  openWbs: number
  pendingAccept: number
  overdueWbs: number
  hours: number
}

export interface OpsBoard {
  kpi: {
    total: number
    running: number
    overdue: number
    milestoneDelayed: number
    openReviewItems: number
    pendingQuotes: number
    myTodos: number
  }
  projects: OpsBoardProjectRow[]
  pendingAccept: OpsBoardWbsRow[]
  overdueWbs: OpsBoardWbsRow[]
  owners: OpsBoardOwnerRow[]
  generatedAt: string
}

/**
 * WBS 行写入载荷（后端 `ProjectTaskIn` 的 camelCase 形态）。
 *
 * 与 `ProjectTask`（出参）的差别：`milestone` / `isCritical` 入参是 0/1（后端按 int 收），
 * 出参才归一成 boolean。
 */
export interface ProjectTaskPayload {
  taskId?: number | null
  taskNo?: string
  taskName?: string
  seq?: number
  groupCode?: string
  ownerId?: number | null
  ownerName?: string
  startDate?: string
  endDate?: string
  progress?: number
  milestone?: number | boolean
  weight?: number
  status?: string
  dependsOn?: string
  remark?: string
  wbsCode?: string
  phase?: string
  isCritical?: number | boolean
}

/** 项目任务（甘特行）：prj_project_task */
export interface ProjectTask {
  id: number
  taskId: number | null
  taskNo: string
  taskName: string
  seq: number
  groupCode: string
  groupText?: string
  ownerId: number | null
  ownerName: string
  startDate: string
  endDate: string
  progress: number
  milestone: boolean
  weight: number
  /** 未开始 pending / 待接收 to_accept / 进行中 doing / 完成 done / 延期 delayed */
  status: 'pending' | 'to_accept' | 'doing' | 'done' | 'delayed'
  dependsOn: string
  /** `template` = 套用工艺模板生成的 WBS 行（模型中心 0.35.0） */
  source: 'auto' | 'manual' | 'template'
  remark: string
  /** —— 模型中心（0.35.0）：WBS 语义（模板行才有值，手工行为空）—— */
  wbsCode: string
  /** 工序阶段（字典 `mc_phase`）：design / process / review / ship */
  phase: string
  isCritical: boolean
  gate: boolean
  /** 该行完成后要自动生成的业务单据类型（工单 / 检验 / 发运） */
  autoDocs: string[]
  templateCode: string
  actualDate: string
  /** —— 工序流转（0.51.0）—— */
  actualManHours: number
  actualCncHours: number
  suggestedManHours: number
  suggestedCncHours: number
  lastProgressAt: string
  lastProgressBy: string
  lastUpdateAt: string
  lastUpdateBy: string
}

/** 项目甘特数据（GET /project/projects/{id}/gantt） */
export interface ProjectGantt {
  projectId: number
  projectNo: string
  projectName: string
  status: string
  progress: number
  startDate: string
  endDate: string
  items: ProjectTask[]
  milestones: ProjectTask[]
  total: number
  created?: number
}

/* ---------------- 模型中心（0.34.0）：项目报价 / 费率卡 / 工艺模板 ---------------- */

/** 统一状态机的一条可走边（GET …/{id}/transitions） */
export interface TransitionItem {
  action: string
  from: string
  to: string
  /** 后端兜底中文名（界面文案一律走 i18n，优先用 labelKey） */
  label: string
  labelKey: string
  perm: string
  needFields: string[]
  needLabels: Record<string, string>
  missingFields: string[]
  allowed: boolean
  /** forbidden / need_fields / 守卫拦截原因 */
  reason: string
}

/** 项目报价状态（`prj_quote` 状态机，英文码） */
export type QuoteStatus = 'draft' | 'approving' | 'approved' | 'rejected' | 'void'

/** 项目报价单：prj_quote（单据标识 = 项目 + 版本号，不取单号） */
export interface ProjectQuote {
  id: number
  projectId: number
  projectNo: string
  projectName: string
  versionNo: string
  laborHours: number
  cncHours: number
  fixtureHours: number
  partHours: number
  rateLabor: number
  rateCnc: number
  materialCost: number
  outsourcedCost: number
  otherCost: number
  /** 服务端唯一口径算出的合计（前端传值被忽略） */
  totalAmount: number
  status: QuoteStatus
  statusText: string
  note: string
  createBy: number | null
  createByName: string
  approvedBy: number | null
  approvedByName: string
  approvedAt: string
  rejectReason: string
  flowInstanceId: number | null
  version: number
  createTime: string
  updateTime: string
}

/** 费率卡目录项（目录由工艺模板派生，`configured=false` = 尚未配费率） */
export interface RateCardItem {
  id: number
  category: 'person' | 'equipment'
  name: string
  hourRate: number
  note: string
  configured: boolean
}

/** 工艺模板工序行 */
export interface ProcessTemplateItem {
  id: number
  seq: number
  code: string
  name: string
  days: number
  weight: number
  dependsOn: string
  isCritical: boolean
  gate: boolean
  phase: string
  autoDocs: string[]
  workCatalog: { name: string; category: string; hours?: number }[]
  taskType?: string
  bizBlock?: string
  center?: string
}

/** 工艺模板：prj_process_template */
export interface ProcessTemplate {
  id: number
  code: string
  name: string
  projectType: string
  itemCount: number
  fixedDays: number
  remark: string
  status: string
  createTime: string
  updateTime: string
  /** 仅 `GET /project/templates/{code}` 返回 */
  items?: ProcessTemplateItem[]
}

/* ---------------- 模型中心（0.35.0）：评审 / 成本归集 / 结项 / WBS 进度 ---------------- */

/** 评审轮次状态（`prj_review` 状态机，英文码） */
export type ReviewStatus = 'open' | 'closed'

/** 评审结论（字典 `mc_review_conclusion`） */
export type ReviewConclusion = 'pending' | 'pass' | 'conditional' | 'fail'

/** 项目评审轮次：prj_review */
export interface ProjectReview {
  id: number
  projectId: number
  projectNo: string
  roundNo: number
  revision: string
  title: string
  wbsCode: string
  reviewDate: string
  participants: string
  customerParticipants?: string
  internalParticipantIds?: number[]
  internalParticipantNames?: string[]
  attachments?: { id: number; name: string; url: string; size: number; contentType?: string }[]
  attachmentIds?: number[]
  conclusion: ReviewConclusion
  status: ReviewStatus
  statusText: string
  remark: string
  closedAt: string
  closedBy: number | null
  closedByName: string
  itemCount: number
  openItemCount: number
  version: number
  createTime: string
  updateTime: string
  /** 仅 `GET /project/reviews/{id}` 返回 */
  items?: ProjectReviewItem[]
}

/** 评审意见：prj_review_item（关闭必须填关闭证据 —— 这是评审闭环的判定依据） */
export interface ProjectReviewItem {
  id: number
  reviewId: number
  projectId: number
  partLocation: string
  viewName: string
  description: string
  ownerId: number | null
  ownerName: string
  dueDate: string
  status: 'open' | 'closed'
  closeEvidence: string
  closedAt: string
  closedBy: number | null
  closedByName: string
  createTime: string
}

/** 成本类型（字典 `mc_cost_type`） */
export type CostType = 'labor' | 'machine' | 'material' | 'outsourced' | 'other'

/** 成本来源（字典 `mc_cost_source`）：只有 `manual` 行允许人工改删 */
export type CostSourceType = 'quote' | 'timesheet' | 'work_order' | 'outsourcing' | 'manual'

/** 项目成本归集台账：prj_cost_ledger（**永不与 `fin_settlement` 合并**） */
export interface ProjectCostLedger {
  id: number
  projectId: number
  projectNo: string
  wbsCode: string
  costType: CostType
  costTypeText: string
  amount: number
  period: string
  sourceType: CostSourceType
  sourceTypeText: string
  sourceNo: string
  note: string
  /** 仅人工录入行可改删；归集链路写入的行服务端一律拒绝（99117） */
  editable: boolean
  version: number
  createTime: string
  updateTime: string
}

/** 项目成本汇总（`GET /project/costs/summary?projectId=`） */
export interface ProjectCostSummary {
  projectId: number
  projectNo: string
  /** 基线 + 实际合计（仅用于对账，**不是**「总成本」） */
  byType: Record<string, number>
  bySource: Record<string, number>
  /** 按成本类型的基线（`source_type='quote'`） */
  baselineByType: Record<string, number>
  /** 按成本类型的实际发生 */
  actualByType: Record<string, number>
  /** 报价基线（`source_type='quote'`） */
  baseline: number
  /** 其余来源合计（实际发生） */
  actual: number
  /** 偏差 = 实际 − 基线（正数 = 超支） */
  variance: number
  /** 语义 = **实际发生合计**（0.52.1 起不再是 baseline + actual） */
  total: number
}

/** 结项单状态（`prj_closure` 状态机；三条边全部由审批引擎驱动） */
export type ClosureStatus = 'docs_ready' | 'approving' | 'archived'

/** 一道结项门禁的现状（`project/gates.py`；未注册的门禁不出现在出参里） */
export interface ClosureGate {
  code: string
  label: string
  passed: boolean
  detail: string
}

/** 结项门禁汇总（`GET /project/closures/gates?projectId=`） */
export interface ClosureGateStatus {
  projectId: number
  projectNo: string
  items: ClosureGate[]
  passed: boolean
  /** 未通过的门禁 code 列表 */
  blocked: string[]
}

/** 项目结项单：prj_closure（一个项目同时只有一张生效单） */
export interface ProjectClosure {
  id: number
  projectId: number
  projectNo: string
  closeDate: string
  archiveList: string
  /** 归档时的成本汇总快照（JSON 文本；台账后续再变也不影响已归档单据） */
  costSummary: string
  finalRevision: string
  status: ClosureStatus
  statusText: string
  flowInstanceId: number | null
  rejectReason: string
  remark: string
  archivedAt: string
  archivedBy: number | null
  archivedByName: string
  version: number
  createTime: string
  updateTime: string
  /** 仅 `GET /project/closures/{id}` 与 `POST …/submit` 返回 */
  gates?: ClosureGate[]
}

/** WBS 进度日志：prj_task_progress_log（轨迹；进度真相仍是 `prj_project_task.progress`） */
export interface ProjectProgressLog {
  id: number
  projectTaskId: number
  projectId: number
  wbsCode: string
  progressBefore: number
  progressAfter: number
  actualDate: string
  note: string
  operatorId: number | null
  operatorName: string
  createTime: string
}

/** 套用工艺模板的落库统计（`POST /project/projects/{id}/apply-template` 的 `applied`） */
export interface ApplyTemplateStats {
  created: number
  updated: number
  tasksCreated: number
  totalDays: number
  compressRounds: number
  stretched: boolean
  spanDays: number
}

/** 自动单据构造结果（`POST /project/projects/{id}/autodocs`；幂等，重复触发不重复建单） */
export interface AutoDocResult {
  docType: string
  wbsCode: string
  /** created / skipped / pending（未登记构造器的类型返回 pending，不报错） */
  status: string
  docNo: string
}

/** 录一次 WBS 进度的返回（`POST /project/project-tasks/{id}/progress`） */
export interface ProgressRecordResult {
  log: ProjectProgressLog
  task: { id: number; progress: number; status: string; actualDate: string }
  projectProgress: number
}

/* ---------------- B9 合规基线：人员授权台账 + 审计证据链 ---------------- */

/** 授权类型 */
export type HrAuthType = 'test_item' | 'device' | 'report_role' | 'signer'

/** 授权角色（报告三级审核） */
export type HrAuthRole = 'preparer' | 'reviewer' | 'approver' | 'signer'

/** 授权状态机 */
export type HrAuthStatus =
  | 'draft'
  | 'approving'
  | 'confirmed'
  | 'active'
  | 'suspended'
  | 'expired'
  | 'revoked'
  | 'rejected'

/** 人员授权台账行（GET /hr/authorizations） */
export interface HrAuthorization {
  id: number
  authNo: string
  userId: number
  userName: string
  deptId: number | null
  deptName: string
  authType: string
  authTypeText: string
  roleCode: string
  roleCodeText: string
  scopeMethod: string
  scopeParams: string
  scopeDeviceId: number | null
  scopeDeviceName: string
  scopeDomain: string
  validFrom: string
  validTo: string
  status: string
  statusText: string
  applicantId: number | null
  applicantName: string
  approverId: number | null
  approverName: string
  approvedAt: string
  activatedAt: string
  flowInstanceId: number | null
  lastReason: string
  remark: string
  createTime: string
}

/**
 * 员工档案详情里的**授权摘要** —— 后端 `hr/employee_router.py` 只下发 8 个字段
 * （不是完整的 `HrAuthorization`）。
 *
 * 此前这里声明成 `HrAuthorization[]`，于是 `authTypeText` / `statusText` 等字段在
 * 运行时**恒为 undefined**，模板里渲染成空白却没有任何类型错误。
 */
export type HrAuthorizationBrief = Pick<
  HrAuthorization,
  'id' | 'authNo' | 'authType' | 'roleCode' | 'scopeMethod' | 'status' | 'validFrom' | 'validTo'
>

/**
 * 员工档案详情里的**代理摘要** —— 后端只下发 10 个字段（不是完整的 `HrDelegate`）。
 * 注意：没有 `scopeText` / `effectiveFrom` / `effectiveTo` / `authId` / `remark` / `createTime`。
 */
export type HrDelegateBrief = Pick<
  HrDelegate,
  | 'id'
  | 'principalId'
  | 'principalName'
  | 'agentId'
  | 'agentName'
  | 'scope'
  | 'positionId'
  | 'status'
  | 'autoTakeover'
  | 'reason'
>

/** 授权变更轨迹（只追加，倒序） */
export interface HrAuthorizationEvent {
  id: number
  eventType: string
  fromStatus: string
  toStatus: string
  operatorId: number | null
  operatorName: string
  reason: string
  effectiveAt: string
  createTime: string
}

/** 授权详情（带变更轨迹） */
export interface HrAuthorizationDetail extends HrAuthorization {
  timeline: HrAuthorizationEvent[]
}

/** 某历史时点的授权状态（回放） */
export interface HrAuthorizationStateAt {
  authorizationId: number
  at: string
  status: string
  effectiveAt: string
  reason: string
  effective: boolean
}

/** 授权变更轨迹条目 */
export interface HrAuthorizationTimeline {
  items: HrAuthorizationEvent[]
}

/** 审计链断链定位信息 */
export interface AuditChainBroken {
  seq: number | null
  rowId: number | null
  reason: string
  expected: string
  actual: string
}

/** 审计链锚点（DB 之外的文件为准） */
export interface AuditChainAnchor {
  seq: number
  hash: string
  at: string
  file: string
  truncated: boolean
  match: boolean | null
}

/** 审计链完整性校验结论（GET /admin/audit-logs/chain/verify） */
export interface AuditChainVerifyResult {
  ok: boolean
  mode: string
  checked: number
  firstSeq: number | null
  lastSeq: number | null
  headSeq: number
  headHash: string
  headMatchesLastRow: boolean
  brokenAt: AuditChainBroken | null
  anchor: AuditChainAnchor | null
  legacyRows: number
  writeFailures: number
  hashAlg: string
  keyVersion: string
}

/** 审计锚点条目（GET /admin/audit-logs/anchors） */
export interface AuditAnchorEntry {
  seq: number
  hash: string
  at: string
  file?: string
}

/** 单条审计证据详情（GET /admin/audit-logs/{id}/evidence） */
export interface AuditEvidenceDetail {
  id: number
  chainSeq: number | null
  prevHash: string
  rowHash: string
  hashAlg: string
  recalculatedHash: string
  hashValid: boolean
  createTime: string
  userId: number | null
  module: string
  action: string
  bizType: string
  bizId: number | string | null
  fieldName: string
  oldValue: string | null
  newValue: string | null
  reason: string | null
  detail: string
  traceId: string
  ip: string
  userAgent: string
}

/** NDA 验签结论（GET /visitor/nda/{id}/verify） */
export interface NdaVerifyResult {
  id: number
  ndaNo: string
  valid: boolean
  verdict: 'valid' | 'invalid' | 'legacy-unverifiable'
  alg: string
  signedBy: string
  signedAt: string
  signedIp: string
  reason: string
}

/** 报告签章验签结论（GET /report/reports/{id}/seal/verify） */
export interface SealVerifyResult {
  id: number
  reportNo: string
  signatureValid: boolean
  contentMatch: boolean
  contentUnavailable: boolean
  alg: string
  sealedBy: string
  sealedAt: string
  contentHash: string
  reason: string
}

/* ================= HR L1 组织架构 / 员工主数据 / 人事事务（B10-1） ================= */

/** 部门（sys_dept，含组织架构扩展列；GET /admin/depts） */
export interface HrDept {
  id: number
  parentId: number | null
  name: string
  code: string
  sort: number
  status: string
  deptType: string
  deptTypeText: string
  siteCode: string
  address: string
  managerId: number | null
  managerName: string
  effectiveFrom: string
  effectiveTo: string
  memberCount: number
  positionCount: number
  createTime: string
}

/** 岗位（hr_position） */
export interface HrPosition {
  id: number
  code: string
  name: string
  deptId: number | null
  deptName: string
  siteId: number | null
  siteName: string
  positionType: string
  positionTypeText: string
  duty: string
  requirement: string
  reportToId: number | null
  reportToName: string
  keyRole: string
  keyRoleText: string
  primaryUserId: number | null
  primaryUserName: string
  backupUserId: number | null
  backupUserName: string
  status: string
  statusText: string
  remark: string
  createTime: string
}

/** 名单管控（黑白名单） */
export interface HrEmployeeControl {
  id: number
  employeeId: number
  userId: number | null
  controlType: string
  controlTypeText: string
  reason: string
  effectiveFrom: string
  effectiveTo: string
  status: string
  remark: string
  createTime: string
}

/** 员工档案行（GET /hr/employees；证件号始终掩码） */
export interface HrEmployee {
  id: number
  employeeNo: string
  userId: number | null
  userName: string
  name: string
  idNo: string
  idType: string
  gender: string
  birthDate: string
  education: string
  major: string
  mobile: string
  email: string
  employType: string
  employTypeText: string
  employStatus: string
  employStatusText: string
  deptId: number | null
  deptName: string
  positionId: number | null
  positionName: string
  hireDate: string
  leaveDate: string
  contractNo: string
  contractStart: string
  contractEnd: string
  emergencyContact: string
  emergencyMobile: string
  status: string
  statusText: string
  remark: string
  createTime: string
}

/** 员工任职（多部门） */
export interface HrEmployeeMembership {
  deptId: number
  deptName: string
  isPrimary: number
  isLeader: number
}

/** 员工档案轨迹条目（人事事务变更 + 组织变更快照） */
export interface HrEmployeeTimelineItem {
  kind: 'employment' | 'org'
  id: number
  empNo: string
  eventType: string
  fromStatus: string
  toStatus: string
  operatorId: number | null
  operatorName: string
  reason: string
  effectiveAt: string
}

/** 员工档案详情（GET /hr/employees/{id}） */
export interface HrEmployeeDetail extends HrEmployee {
  controls: HrEmployeeControl[]
  memberships: HrEmployeeMembership[]
  timeline: HrEmployeeTimelineItem[]
  authorizations: HrAuthorizationBrief[]
  delegates: HrDelegateBrief[]
  employments: HrEmploymentBrief[]
}

/** 人事事务简表项（嵌在员工详情里） */
export interface HrEmploymentBrief {
  id: number
  empNo: string
  eventType: string
  status: string
  effectiveDate: string
  reason: string
}

/** 人事事务（hr_employment） */
export interface HrEmployment {
  id: number
  empNo: string
  eventType: string
  eventTypeText: string
  employeeId: number
  userId: number | null
  userName: string
  deptId: number | null
  deptName: string
  newDeptId: number | null
  newDeptName: string
  positionId: number | null
  positionName: string
  newPositionId: number | null
  newPositionName: string
  effectiveDate: string
  reason: string
  status: string
  statusText: string
  flowInstanceId: number | null
  applicantId: number | null
  applicantName: string
  approverId: number | null
  approverName: string
  approvedAt: string
  remark: string
  createAccount: number
  accountUsername: string
  createTime: string
}

/** 人事事务变更轨迹（只追加，倒序） */
export interface HrEmploymentEvent {
  id: number
  employmentId: number
  empNo: string
  eventType: string
  fromStatus: string
  toStatus: string
  operatorId: number | null
  operatorName: string
  reason: string
  effectiveAt: string
}

/** 人事事务详情 */
export interface HrEmploymentDetail extends HrEmployment {
  timeline: HrEmploymentEvent[]
  employee: { id: number; employeeNo: string; name: string; employStatus: string; userId: number } | null
  effect?: HrEmploymentEffect
}

/** 生效副作用摘要 */
export interface HrEmploymentEffect {
  account: Record<string, unknown>
  notes: string[]
  revokedAuth?: number
  expiredDelegates?: number
  clearedPositions?: number
}

/** 代理人（AB 角 / 临时代理） */
export interface HrDelegate {
  id: number
  principalId: number
  principalName: string
  agentId: number
  agentName: string
  scope: string
  scopeText: string
  positionId: number | null
  authId: number | null
  reason: string
  effectiveFrom: string
  effectiveTo: string
  status: string
  autoTakeover: number
  remark: string
  createTime: string
}

/** 组织变更快照（只追加，倒序） */
export interface HrOrgChange {
  id: number
  objectType: string
  objectTypeText: string
  objectId: number
  objectName: string
  changeType: string
  changeTypeText: string
  before: Record<string, unknown>
  after: Record<string, unknown>
  operatorId: number | null
  operatorName: string
  effectiveAt: string
  reason: string
  createTime: string
}

/** 组织下拉选项（GET /hr/org/options） */
export interface HrOrgOptions {
  sites: { value: number; label: string; siteCode: string; deptType: string }[]
  depts: { value: number; label: string; parentId: number | null; deptType: string }[]
  positions: {
    value: number
    label: string
    code: string
    deptId: number | null
    keyRole: string
    primaryUserId: number | null
    primaryUserName: string
    backupUserId: number | null
    backupUserName: string
  }[]
  keyPositions: {
    value: number
    label: string
    keyRole: string
    keyRoleText: string
    primaryUserId: number | null
    primaryUserName: string
    backupUserId: number | null
    backupUserName: string
  }[]
  deptTypes: { value: string; label: string }[]
  positionTypes: { value: string; label: string }[]
  keyRoles: { value: string; label: string }[]
}

/** 员工下拉选项（GET /hr/employees/options） */
export interface HrEmployeeOption {
  value: number
  label: string
  sub: string
  employStatus: string
  deptName: string
  userId: number
}

/** 变更日志条目（Keep a Changelog）：GET /admin/changelog */
export interface ChangelogItem {
  text: string
  children: string[]
}

/** 变更日志分类：added / changed / deprecated / removed / fixed / security */
export interface ChangelogSection {
  type: string
  items: ChangelogItem[]
}

/** 变更日志版本条目 */
export interface ChangelogRelease {
  version: string
  date: string
  sections: ChangelogSection[]
}

export interface ChangelogPayload {
  currentVersion: string
  latestVersion: string
  latestDate: string
  releases: ChangelogRelease[]
}

/* ---------------- B11 知识与文档中心 + 全站回收站 ---------------- */

/** 文档分类节点（多级树，管理员可自定义层级） */
export interface KnowledgeCategory {
  id: number
  name: string
  code: string
  parentId: number | null
  level: number
  path: string
  sort: number
  description: string
  status: string
  /** 该分类下文档数（含子树） */
  docCount: number
  children: KnowledgeCategory[]
}

/** 知识空间：personal 个人空间 / shared 共享空间 */
export interface KnowledgeSpace {
  id: number
  name: string
  type: string
  ownerId: number | null
  ownerName: string
  deptId: number | null
  description: string
  status: string
  /** 是否置顶（微盘左栏「置顶」分组） */
  pinned: number
  /** 归属部门名称（共享空间分组用） */
  deptName: string
  createTime: string
  usedSize?: number
  quotaMb?: number
  permLevel?: number
}

/** 文件夹（归属空间，可单独对外分享） */
export interface KnowledgeFolder {
  id: number
  name: string
  spaceId: number
  categoryId: number | null
  parentId: number | null
  path: string
  level: number
  description: string
  status: string
  createTime: string
  children?: KnowledgeFolder[]
}

/** 文档主表 */
export interface KnowledgeDocument {
  id: number
  code: string
  title: string
  spaceId: number
  folderId: number | null
  categoryId: number | null
  ownerId: number | null
  ownerName: string
  editorIds: number[]
  currentVersion: number
  fileId: number | null
  ext: string
  size: number
  tags: string
  docType: string
  status: string
  summary: string
  source: string
  publishedAt: string
  expiredAt: string
  /** 当前用户的权限档位：read / edit / manage */
  perm: string
  caps?: string[]
  permLevel: number
  createBy: number | null
  createTime: string
  updateTime: string
}

/** 文档版本历史条目 */
export interface KnowledgeVersion {
  id: number
  documentId: number
  versionNo: number
  fileId: number | null
  fileName: string
  ext: string
  size: number
  comment: string
  operatorId: number | null
  operatorName: string
  createTime: string
}

/** 授权条目 */
export interface KnowledgePermission {
  id: number
  resourceType: string
  resourceId: number
  subjectType: string
  subjectId: number | null
  subjectName: string
  perm: string
  permLevel: number
  isExternal: number
  expireAt: string
  createTime: string
  effect?: string
  actions?: string[]
  propagate?: number
  resourceKey?: string
  targetLabel?: string
  expired?: boolean
}

/** 外部分享链接 */
export interface KnowledgeShareLink {
  id: number
  token: string
  title: string
  resourceType: string
  resourceId: number
  perm: string
  requirePhone: boolean
  expireAt: string
  maxUpload: number
  uploadCount: number
  downloadCount: number
  status: string
  creatorName: string
  remark: string
  createTime: string
}

/** 新建分享链接的返回值 */
export interface KnowledgeShareLinkCreated {
  id: number
  token: string
  title: string
  perm: string
  requirePhone: boolean
  expireAt: string
  status: string
  url: string
}

/** 在线预览结果 */
export interface KnowledgePreview {
  /** image / pdf / html / text / none */
  kind: string
  ext?: string
  text?: string
  /** Word / Excel / PPT / CSV 的带版式片段（服务端已转义） */
  html?: string
  url?: string
  pages?: number
  message?: string
}

/** 知识中心设置（格式 / 大小上限） */
export interface KnowledgeSettings {
  allowedExt: string[]
  maxMb: number
  previewMaxChars: number
  defaultAllowedExt: string[]
  storageBackend?: 'local' | 'nas'
  storageRoot?: string
  effectiveStorageRoot?: string
  sharedDefaultRead?: boolean
  allowExternalLink?: boolean
  allowSelfAcl?: boolean
  linkDefaultExpireDays?: number
  linkDefaultPerm?: string
  quotaEnabled?: boolean
  personalQuotaMb?: number
  auditDownload?: boolean
  auditPreview?: boolean
}

export type FileHubResourceType = 'space' | 'folder' | 'document' | 'attachment' | 'path'

export interface AclRuleInput {
  resourceType: FileHubResourceType
  resourceId: number
  resourceKey: string
  subjectType: 'user' | 'role' | 'dept'
  subjectId: number
  subjectName: string
  effect: 'allow' | 'deny'
  perm: 'read' | 'edit' | 'manage'
  actions: string[]
  propagate: number
  expireAt: string | null
}

export interface FileHubItem {
  kind: 'kb' | 'attachment'
  id: number
  domain: string
  domainLabel: string
  title: string
  ext: string
  size: number
  ownerId: number | null
  ownerName: string
  spaceId: number | null
  folderId: number | null
  code: string
  docStatus: string
  currentVersion: number
  perm: string
  permLevel: number
  caps: string[]
  createTime: string
  updateTime: string
}

export interface FileHubOverview {
  spaceCount: number
  visibleDocCount: number
  visibleDocSize: number
  personalQuotaMb: number
  storage: { mode: string; root: string; totalGb: number; freeGb: number }
  canManageAcl: boolean
  acl: { ruleCount: number; denyCount: number; expiringSoon: number; activeLinks: number } | null
}

export interface AclTraceItem {
  allowed: boolean
  source: string
  sourceLabel: string
  ruleId: number
  viaLabel?: string
  inherited: boolean
}

export interface AclEffectiveResult {
  resourceType: string
  resourceId: number
  resourceKey: string
  targetLabel: string
  userId: number
  userName: string
  caps: string[]
  level: number
  perm: string
  trace: Record<string, AclTraceItem>
}

export interface AclTargetOption {
  id: number
  resourceKey: string
  label: string
  sub: string
}

/** 回收站条目 */
export interface RecycleEntry {
  id: number
  module: string
  resource: string
  resourceId: number
  title: string
  deletedBy: number | null
  deletedByName: string
  deletedAt: string
  purgeAfter: string
  status: string
  /** 当前保留期天数（天） */
  retentionDays: number
  purgedAt: string
}

/** 批量上传结果（逐文件成败） */
export interface KnowledgeBatchResult {
  items: { name: string; ok: boolean; documentId?: number; title?: string; message?: string }[]
  total: number
  success: number
}

/** 微盘式浏览：目录下的子文件夹 */
export interface KnowledgeBrowseFolder {
  id: number
  name: string
  spaceId: number
  categoryId: number | null
  parentId: number | null
  path: string
  level: number
  description: string
  status: string
  createTime: string
  /** 该文件夹下可见文档数 */
  docCount: number
  /** 存在生效的外部分享链接 */
  externalAccess: boolean
  /** 设置了成员权限（限制成员） */
  restricted: boolean
}

/** 微盘式浏览：目录下的文档（附加浏览标记） */
export interface KnowledgeBrowseDocument extends KnowledgeDocument {
  /** 最近一次更新的操作人 */
  updaterName: string
  /** 存在生效的外部分享链接 */
  externalAccess: boolean
  /** 设置了成员权限（限制成员） */
  restricted: boolean
}

/** 微盘式浏览结果 */
export interface KnowledgeBrowseResult {
  /** 当前所在空间（未指定空间时为 null） */
  space: KnowledgeSpace | null
  /** 文件夹面包屑（根 → 当前） */
  breadcrumb: { id: number; name: string; spaceId: number }[]
  /** 我自己的文档统计（存储用量） */
  stats: { myDocCount: number; mySize: number }
  folders: KnowledgeBrowseFolder[]
  documents: PageResult<KnowledgeBrowseDocument>
}

/** 外部分享：链接信息（公开） */
export interface PublicShareInfo {
  title: string
  perm: string
  requirePhone: boolean
  status: string
  remark: string
  expireAt: string
}

/** 外部分享：文档摘要（公开，不含内部人员信息） */
export interface PublicShareDocument {
  id: number
  title: string
  ext: string
  size: number
  docType: string
  version: number
  updateTime: string
}

/* ---------------- B6/B7/B8 新增错误码（镜像 backend/app/core/response.py） */

/* ---------------- 模型中心（0.36.0）：单据台账（数模资产与 CAM / MES 执行） ---------------- */

/** 台账可写字段的控件类型（`modelcenter/fieldspec.py::Field.kind`） */
export type LedgerFieldKind =
  | 'text'
  | 'textarea'
  | 'number'
  | 'int'
  | 'date'
  | 'select'
  | 'soft_ref'
  | 'ref_select'

/** 台账的一个可写字段（`GET …/meta` 的 `fields[]`，`key` 是**列名** snake_case） */
export interface LedgerField {
  key: string
  /** 后端兜底中文名（界面文案优先走 i18n `<ns>.field.<key>`，缺失时回落到它） */
  label: string
  kind: LedgerFieldKind
  required: boolean
  /** 硬引用类型码（project / asset / tool / person / supplier / part / plan / fixture） */
  ref: string
  maxLen: number
  options: Record<string, string>
  /** number / int 的闭区间边界（0.58.1 起 meta 下发；null = 不限）。前端只做即时提示，服务端仍是权威校验 */
  min?: number | null
  max?: number | null
}

/** 状态词表的一项（英文码 + 后端中文标签） */
export interface LedgerState {
  value: string
  label: string
}

/** 表单元数据：状态词表 + 枚举选项 + 字段规格（前端下拉 / 表单 / 校验的数据源） */
export interface LedgerMeta {
  flow: string
  states: LedgerState[]
  /** `{列名: {英文码: 中文标签}}` */
  options: Record<string, Record<string, string>>
  fields: LedgerField[]
}

/** `GET …/{id}/transitions` 的出参 */
export interface LedgerTransitions {
  id: number
  status: string
  statusText: string
  items: TransitionItem[]
}

/**
 * 台账行的公共骨架（`modelcenter/ledger.py::out_base`）+ 各域自己的 camelCase 字段。
 *
 * 域字段用索引签名兜底（11 类单据字段各不相同），页面里取值时用 `String(row.xxx)` 收口。
 */
export interface LedgerRow {
  id: number
  status: string
  statusText: string
  version: number
  createTime: string
  updateTime: string
  [key: string]: unknown
}

/* ---------------- 集成适配（模型中心 0.38.0） ---------------- */

/** 集成连接配置（`intg_link`） */
export interface IntgLink {
  id: number
  linkKey: string
  name: string
  system: string
  direction: string
  endpoint: string
  status: string
  /** 代码适配器是否已接入（企微/邮件已实现） */
  adapterReady: boolean
  /** 凭据是否已配置就绪 */
  configReady?: boolean
  /** 连接启用且凭据就绪，可真实外发 */
  usable?: boolean
  unreadyReason?: string
  lastTestAt?: string
  lastTestResult?: string
  lastSyncAt: string
  remark: string
  version: number
  createTime: string
  updateTime: string
}

/** 集成执行任务（`intg_job`）—— 对外推送的留痕，**没有删除端点** */
export interface IntgJob {
  id: number
  linkKey: string
  direction: string
  bizType: string
  bizNo: string
  payload: string
  status: string
  attempt: number
  maxAttempts: number
  lastError: string
  result: string
  requestedBy: string
  finishedAt: string
  isStub?: number
  errorKind?: string
  nextRetryAt?: string
  idempotencyKey?: string
  createTime: string
  updateTime: string
}

/* ---------------- 门户「项目进度」（模型中心 0.38.0） ---------------- */

/** 门户端不分页的列表信封 */
export interface PortalList<T> {
  items: T[]
  total: number
}

/**
 * 门户可见的项目（**进度口径白名单**）。
 *
 * 出参只有这 8 个键 —— 报价 / 工时 / 成本 / 费率 / 内部评审 / 客户供应商主数据
 * 一律不下发；项目状态**不给中文标签**（`prj_project` 没注册状态机，标签在前端 i18n）。
 */
export interface PortalMcProject {
  id: number
  projectNo: string
  name: string
  status: string
  progress: number
  startDate: string
  endDate: string
  currentRevision: string
}

/** 门户可见的里程碑（**只回门禁行** `milestone != 0`，不暴露完整 WBS） */
export interface PortalMcMilestone {
  id: number
  wbsCode: string
  name: string
  phase: string
  startDate: string
  endDate: string
  actualDate: string
  progress: number
  status: string
}

/** 门户可见的发运单（已作废的不下发） */
export interface PortalMcShipment {
  id: number
  shipmentNo: string
  projectId: number
  projectNo: string
  planDate: string
  shipDate: string
  carrier: string
  trackingNo: string
  address: string
  contact: string
  contactPhone: string
  qty: number | null
  weight: number | null
  packageCount: number | null
  signDate: string
  signer: string
  status: string
  statusText: string
}

/* ---------------- 模型中心平台能力（0.39.0）：BI / 看板 / 数据质量 / 扫描 ---------------- */

/** 状态分布行（英文码 + **服务端下发**的中文标签；前端不写死状态词） */
export interface McStatusRow {
  status: string
  statusText: string
  count: number
}

/** 成本汇总（与 `project/service.py::cost_summary` 同一套分桶：基线 = 报价，其余 = 实际） */
export interface McCostTotals {
  byType: Record<string, number>
  bySource: Record<string, number>
  baseline: number
  actual: number
  total: number
}

/** 当前风险（**现算**口径，与扫描日志无关；`link` 是处理页路径） */
export interface McLiveRisk {
  kind: string
  kindText: string
  count: number
  link: string
}

/** 全站 KPI 总览（`GET /modelcenter/bi/summary`） */
export interface McBiSummary {
  asOf: string
  project: { total: number; open: number; byStatus: McStatusRow[] }
  workOrder: { total: number; done: number; doneRate: number; byStatus: McStatusRow[] }
  quality: {
    inspections: number
    judged: number
    pass: number
    fail: number
    passRate: number
    ncrOpen: number
    capaOpen: number
    capaOverdue: number
    audits: number
  }
  asset: { maintOrders: number; turntableJobs: number; live: McLiveRisk[]; liveTotal: number }
  delivery: { total: number; signed: number; awaitingSign: number; byStatus: McStatusRow[] }
  cost: McCostTotals
  scan: { lastScanDate: string; logTotal: number }
}

/** 成本看板里的项目行（逐项目 `cost_summary` + 项目身份） */
export interface McCostProjectRow extends McCostTotals {
  projectId: number
  projectNo: string
  projectName: string
  status: string
  statusText: string
}

/** 按期间成本（0.58.1 起基线与实际**分列**，服务端不再混加，FB202612150009） */
export interface McPeriodAmount {
  period: string
  baseline: number
  actual: number
}

/** 项目成本归集看板（`GET /modelcenter/bi/cost`） */
export interface McBiCost {
  /** 口径说明 —— **服务端下发，前端不写死** */
  caliber: string
  caliberEn: string
  items: McCostProjectRow[]
  byPeriod: McPeriodAmount[]
  total: McCostTotals
  costTypes: string[]
  costSources: string[]
}

/** 重算明细行（`action` = created / updated） */
export interface McRecalcItem {
  projectId: number
  projectNo: string
  sourceType: string
  sourceNo: string
  costType: string
  amount: number
  action: string
}

/** 幂等重算结果（`POST /modelcenter/bi/cost/recalc`） */
export interface McRecalcResult {
  projectCount: number
  created: number
  updated: number
  skipped: number
  items: McRecalcItem[]
  truncated: boolean
}

/** 结项门禁（注册表：未注册的门禁不出现在出参里） */
export interface McGate {
  code: string
  label: string
  passed: boolean
  detail: string
}

/** 项目全生命周期行（`GET /modelcenter/views/project-lifecycle`） */
export interface McLifecycleRow {
  projectId: number
  projectNo: string
  projectName: string
  status: string
  statusText: string
  progress: number
  startDate: string
  endDate: string
  wbs: { total: number; done: number; rate: number }
  review: { rounds: number; openRounds: number; openItems: number }
  cost: McCostTotals
  shipment: { total: number; signed: number }
  closure: { status: string; statusText: string; archivedAt: string }
  gates: McGate[]
  gatesPassed: boolean
  blockedGates: string[]
}

export interface McLifecycleView {
  items: McLifecycleRow[]
  total: number
}

export interface McInspectionTypeRow {
  type: string
  typeText: string
  total: number
  pass: number
  fail: number
  passRate: number
}

export interface McSeverityRow {
  severity: string
  severityText: string
  count: number
}

export interface McDispositionRow {
  disposition: string
  dispositionText: string
  count: number
}

export interface McKpiRow {
  id: number
  kpiCode: string
  kpiName: string
  period: string
  target: number | null
  actual: number | null
  unit: string
  owner: string
  status: string
  statusText: string
}

/** 质量体系看板（`GET /modelcenter/views/quality`） */
export interface McQualityView {
  asOf: string
  inspection: {
    total: number
    judged: number
    pass: number
    fail: number
    passRate: number
    byType: McInspectionTypeRow[]
  }
  ncr: {
    total: number
    open: number
    byStatus: McStatusRow[]
    bySeverity: McSeverityRow[]
    byDisposition: McDispositionRow[]
  }
  capa: { total: number; open: number; overdue: number; byStatus: McStatusRow[] }
  audit: { total: number; findings: number; nonconformities: number; byStatus: McStatusRow[] }
  doc: { total: number; approved: number; due: number; byStatus: McStatusRow[] }
  kpi: McKpiRow[]
}

export interface McEnergyRow {
  scope: string
  unit: string
  records: number
  amount: number
}

/** 资源与成本看板（`GET /modelcenter/views/resource-cost`） */
export interface McResourceCostView {
  asOf: string
  caliber: string
  caliberEn: string
  cost: McCostTotals
  byPeriod: McPeriodAmount[]
  topProjects: {
    projectId: number
    projectNo: string
    projectName: string
    baseline: number
    actual: number
    variance: number
  }[]
  maint: { orders: number; cost: number; overdue: number }
  turntable: { jobs: number; hours: number }
  energy: McEnergyRow[]
}

/** 扫描发现留痕行（`mc_scan_log`，只追加、无改删端点） */
export interface McScanLogRow {
  id: number
  kind: string
  kindText: string
  refTable: string
  refNo: string
  refId: number | null
  dueDate: string
  severity: string
  title: string
  detail: string
  scanDate: string
  createTime: string
}

/** 本次扫描**新写入**的发现 */
export interface McScanFinding {
  kind: string
  kindText: string
  refTable: string
  refNo: string
  refId: number | null
  dueDate: string
  severity: string
  title: string
  detail: string
}

/** 一次扫描的结果（`POST /modelcenter/qc/scan`，幂等：同 `(kind, ref_no, due_date)` 不写两行） */
export interface McScanResult {
  scanDate: string
  kinds: string[]
  created: number
  skipped: number
  notified: number
  byKind: Record<string, { found: number; created: number; skipped: number }>
  items: McScanFinding[]
}

/** 一条悬空软引用检查（单条失败只标 `skipped`，整个接口不 500） */
export interface McOrphanCheck {
  code: string
  label: string
  table: string
  column: string
  refTable: string
  refColumn: string
  count: number
  skipped: boolean
  error: string
}

export interface McOrphanItem {
  code: string
  label: string
  table: string
  column: string
  refTable: string
  refColumn: string
  rowId: number
  rowLabel: string
  refValue: string
}

/** 悬空软引用样本（**只读诊断，不清洗**） */
export interface McOrphans {
  total: number
  checks: McOrphanCheck[]
  items: McOrphanItem[]
}

export interface McDuplicateGroup {
  code: string
  label: string
  table: string
  columns: string[]
  key: Record<string, string>
  count: number
  ids: number[]
}

/** 同键多行分组（**只读诊断，不合并、不删除**） */
export interface McDuplicates {
  total: number
  groups: McDuplicateGroup[]
}

/** 数据质量总览（`GET /modelcenter/qc/summary`） */
export interface McQcSummary {
  scanLog: {
    total: number
    byKind: { kind: string; kindText: string; count: number }[]
    bySeverity: { severity: string; count: number }[]
    lastScanDate: string
  }
  live: McLiveRisk[]
  liveTotal: number
  orphans: { total: number; checks: McOrphanCheck[] }
  duplicates: { total: number }
}

/** 平台自检（`GET /modelcenter/ping`，仅登录） */
export interface McPing {
  status: string
  flowCount: number
  stateLabelCount: number
}

export interface McFlowState {
  code: string
  label: string
}

export interface McFlowEdge {
  action: string
  from: string
  to: string
  perm: string
  needFields: string[]
  label: string
}

/** 已注册状态机（`GET /modelcenter/flows`，诊断用，不含业务数据） */
export interface McFlow {
  code: string
  label: string
  model: string
  field: string
  states: McFlowState[]
  edges: McFlowEdge[]
}

/* ---------------- 工作台「我今天要做的」（N4 / 0.43.0） ---------------- */

/** 审批待办行（`GET /workbench/my-work`） */
export interface MyWorkApprovalItem {
  taskId: number
  instanceId: number
  bizType: string
  bizId: number
  title: string
  nodeName: string
  initiatorName: string
  createTime: string
  /** 服务端下发的深链，前端不做跳转规则判断 */
  link: string
}

/** 我负责的任务行 */
export interface MyWorkTaskItem {
  id: number
  taskNo: string
  taskName: string
  planFinishDate: string
  overdue: boolean
  link: string
}

/** 指派给我的工单行 */
export interface MyWorkOrderItem {
  id: number
  workOrderNo: string
  projectNo: string
  partNo: string
  processStepNo: string
  status: string
  statusText: string
  link: string
}

/** 待我处理的检验行 */
export interface MyWorkInspectionItem {
  id: number
  inspectionNo: string
  inspectionType: string
  projectNo: string
  partNo: string
  sourceNo: string
  status: string
  statusText: string
  inspectDate: string
  link: string
}

/**
 * 一段聚合。`key` 决定用哪种行类型渲染：
 * `approval` / `task` / `workOrder` / `inspection`。
 * **无权限的段不返回**（不是空数组）。
 */
export interface MyWorkSection {
  key: 'approval' | 'task' | 'workOrder' | 'inspection'
  count: number
  items: (MyWorkApprovalItem | MyWorkTaskItem | MyWorkOrderItem | MyWorkInspectionItem)[]
}

export interface MyWork {
  sections: MyWorkSection[]
  total: number
}

/* ---------------- 访客自助预约（对外免登录，0.44.0） ---------------- */

/** 对外单据出参 —— 后端是显式白名单，这里**刻意没有** id / flowInstanceId / hostUserId / remark */
export interface PublicVisit {
  visitNo: string
  visitorName: string
  visitorCompany: string
  visitorType: string
  idType: string
  /** 已掩码（前 4 + 星 + 后 4） */
  idNo: string
  phone: string
  plateNo: string
  companionCount: number
  companionNames: string
  hostName: string
  hostDeptName: string
  purpose: string
  zoneNames: string
  planStart: string
  planEnd: string
  checkinAt: string
  checkoutAt: string
  status: string
  statusText: string
  credentialNo: string
  credentialStatus: string
  credentialValidFrom: string
  credentialValidTo: string
  createTime: string
  canCancel: boolean
  /** 办理进度 —— 只有 action / nodeName / at，**没有审批人与审批意见** */
  timeline?: PublicVisitTimelineNode[]
}

/** 审批时间线节点（对外只回三段：动作 / 节点名 / 时间） */
export interface PublicVisitTimelineNode {
  action: string
  nodeName: string
  at: string
}

export interface PublicVisitApplyInput {
  visitorName: string
  phone: string
  visitorCompany: string
  visitorType: string
  idType?: string
  idNo?: string
  plateNo?: string
  companionCount?: number
  companionNames?: string
  hostName?: string
  hostDept?: string
  purpose: string
  zoneIds: number[]
  planStart: string
  planEnd: string
  ndaSigned?: boolean
  remark?: string
  inviteToken?: string
}

/** 提交成功：只回单号 + 查询令牌（令牌是 bearer，别的地方不再出现） */
export interface PublicVisitApplyResult {
  visitNo: string
  token: string
  status: string
  statusText: string
}

export interface PublicVisitLookupResult {
  visitNo: string
  token: string
}

/** 公开区域选项（出参比门户版窄：不暴露 needExtraApproval / needEscort） */
export interface PublicVisitZone {
  id: number
  name: string
  zoneType: string
  zoneTypeText: string
  securityLevel: number
  needNda: boolean
}

/** 员工邀请链接的预填数据 —— 只回姓名与部门 */
export interface PublicVisitInviteInfo {
  hostName: string
  hostDeptName: string
}

/** 员工生成的邀请链接（内部端点） */
export interface VisitorInviteLink {
  url: string
  expireAt: string
  hostName: string
}

/* ---------------- 门岗看板（0.44.0） ---------------- */

export interface GuardBoardItem {
  id: number
  visitNo: string
  visitorName: string
  visitorCompany: string
  visitorType: string
  visitorTypeText: string
  phone: string
  plateNo: string
  companionCount: number
  companionNames: string
  hostName: string
  hostDeptName: string
  purpose: string
  zoneNames: string
  planStart: string
  planEnd: string
  status: string
  statusText: string
  credentialNo: string
  checkinAt: string
  checkoutAt: string
  /** 门岗手续（0.85.0） */
  idDeposit: boolean
  idDepositedAt: string
  phoneDeposit: boolean
  phoneDepositedAt: string
  cardNo: string
  cardIssuedAt: string
  cardReturnedAt: string
}

export interface GuardBoard {
  items: GuardBoardItem[]
  /** 各状态计数（含 `all`），在 status 过滤**之前**统计 */
  counts: Record<string, number>
  scope: string
  date: string
}

/** VIP 通行卡（0.86.0）：办公室发放的长期卡；expired 是读时状态（库里无该值） */
export interface VipPass {
  id: number
  passNo: string
  holderName: string
  holderPhone: string
  idType: string
  idNo: string
  customerId: number | null
  customerName: string
  cardNo: string
  custody: string
  custodyText: string
  plateNo: string
  zoneIds: string
  zoneNames: string
  validFrom: string
  validTo: string
  status: string
  rawStatus: string
  statusText: string
  issuedById: number | null
  issuedByName: string
  remark: string
  createTime: string
  updateTime: string
}

/** VIP 通行卡发放 / 编辑入参（zoneIds 是 id 数组，与出参的逗号串不同） */
export interface VipPassInput {
  holderName: string
  holderPhone?: string
  idType?: string
  idNo?: string
  customerName?: string
  cardNo?: string
  custody?: string
  plateNo?: string
  zoneIds?: number[]
  validFrom?: string
  validTo?: string
  remark?: string
}

/** 货运车辆登记（0.87.0）：双墩路大门，发货人 H5 登记 → 门岗留存 → 收货人接车 → 离场 */
export interface FreightRecord {
  id: number
  freightNo: string
  shipperCompany: string
  shipperName: string
  shipperPhone: string
  goodsName: string
  receiverUserId: number | null
  receiverName: string
  plateNo: string
  driverName: string
  driverPhone: string
  docType: string
  docTypeText: string
  docNo: string
  docDeposited: boolean
  docDepositedAt: string
  phoneDeposited: boolean
  phoneDepositedAt: string
  status: string
  statusText: string
  escortedAt: string
  leftAt: string
  source: string
  remark: string
  createTime: string
  updateTime: string
}

/** 对外货运登记状态（白名单出参，不含接收人 id / 证件 / 内部 id） */
export interface PublicFreight {
  freightNo: string
  shipperCompany: string
  shipperName: string
  shipperPhone: string
  goodsName: string
  receiverName: string
  plateNo: string
  status: string
  statusText: string
  escortedAt: string
  leftAt: string
  createTime: string
  canCancel: boolean
}

export interface PublicFreightInput {
  shipperCompany: string
  shipperName?: string
  shipperPhone: string
  goodsName: string
  receiverName: string
  receiverDept?: string
  plateNo: string
  driverName?: string
  driverPhone?: string
  remark?: string
}

/** 公开通行证（门岗 / 前台扫码看到的只读页） */
export interface PublicVisitPass {
  visitNo: string
  visitorName: string
  hostName: string
  credentialNo: string
  status: string
  validFrom: string
  validTo: string
  zoneNames: string
  checkinAt: string
}

/* ---------------- 资产计量与校准（0.45.0） ---------------- */

/** 资源候选（`GET /asset/resources/options`） */
export interface MetrologyResourceOption {
  code: string
  name: string
  objectType: string
  deptName: string
  status: string
}

/** 器具候选（`GET /asset/metrology/instruments/options`） */
export interface MetrologyInstrumentOption {
  id: number
  code: string
  name: string
  resourceCode: string
  status: string
  statusText: string
}

/** 机构候选（`GET /asset/metrology/agencies/options`） */
export interface MetrologyAgencyOption {
  code: string
  name: string
  type: string
  qualValidTo: string
  status: string
  usable: boolean
}

/** 器具台账行（`GET /asset/metrology/instruments`） */
export interface MetrologyInstrumentRow extends LedgerRow {
  instrumentNo: string
  resourceCode: string
  instrumentName: string
  category: string
  categoryText: string
  measureRange: string
  accuracy: string
  cycleMonths: number | null
  cycleDays: number | null
  lastDate: string
  nextDate: string
  days: number | null
  expireState: 'overdue' | 'near' | 'normal' | 'none'
  mandatory: boolean
  agencyName: string
  deptName: string
  custodianName: string
  traceType: string
  traceTypeText: string
  lastCertNo: string
}

/** 计划台账行（`GET /asset/metrology/plans`） */
export interface MetrologyPlanRow extends LedgerRow {
  planNo: string
  instrumentNo: string
  instrumentName: string
  planType: string
  planTypeText: string
  planDate: string
  ownerName: string
  source: string
  certNo: string
  agencyName: string
  overdue: boolean
}

/** 机构台账行（`GET /asset/metrology/agencies`） */
export interface MetrologyAgencyRow extends LedgerRow {
  code: string
  name: string
  type: string
  typeText: string
  qualType: string
  qualTypeText: string
  qualNo: string
  qualValidTo: string
  qualState: 'valid' | 'expiring' | 'expired' | 'none'
  rating: string
  contact: string
  phone: string
  usable: boolean
}

/** 证书行（`GET /asset/metrology/certificates`） */
export interface MetrologyCertRow {
  id: number
  certNo: string
  version: number
  isLatest: boolean
  versionCount: number
  prevVersionId: number | null
  instrumentId: number
  instrumentNo: string
  instrumentName: string
  planId: number | null
  certType: string
  certTypeText: string
  agencyName: string
  conclusion: string
  conclusionText: string
  issueDate: string
  validTo: string
  uncertainty: string
  limitScope: string
  ocrExtracted: boolean
  uploadedBy: string
  legacyFilePath: string
  hasFile: boolean
  fileId: number | null
  fileName: string
  fileSize: number
  fileHash: string
  remark: string
  // ---- 复核（B6，0.49.0）----
  status: string
  statusText: string
  reviewedBy: string
  reviewedAt: string
  reviewComment: string
  rejectReason: string
  signatureValid: boolean
  createTime: string
  updateTime: string
}

/** 预警行（`GET /asset/metrology/alerts`） */
export interface MetrologyAlertRow {
  id: number
  instrumentNo: string
  instrumentName: string
  resourceCode: string
  nextDate: string
  days: number
  level: 'critical' | 'high' | 'warn'
  mandatory: boolean
  strongCategory: string
  status: string
  statusText: string
  deptName: string
  custodianName: string
  agencyName: string
}

/** 统计卡（`GET /asset/metrology/summary`） */
export interface MetrologySummary {
  total: number
  qualified: number
  limited: number
  stopped: number
  pending: number
  mandatory: number
  overdue: number
  near: number
  strongOverdue: number
  nearDays: number
}

/** 豁免单（`GET /asset/metrology/exemptions`） */
export interface MetrologyExemptionRow {
  id: number
  exemptionNo: string
  instrumentId: number
  resourceId: number | null
  reason: string
  validFrom: string
  validTo: string
  approvedBy: string
  status: string
  remark: string
  createTime: string
}

/** 计划日历（`GET /asset/metrology/plans/calendar`） */
export interface MetrologyCalendar {
  year: number
  month: number
  firstDay: string
  lastDay: string
  firstWeekday: number
  daysInMonth: number
  byDay: Record<string, Array<Record<string, unknown>>>
  summary: Record<string, number>
}

/** 批量发起 / 年度生成 / 提醒 / 自动停用的出参 */
export interface MetrologyActionResult {
  requested?: number
  created?: number
  skipped?: number
  messages?: number
  scanned?: number
  stopped?: number
  exempted?: number
  detail?: Array<Record<string, unknown>>
  [key: string]: unknown
}

/* ---------------- 计量 B1b（0.45.0） ---------------- */

export interface CheckTemplateRow extends LedgerRow {
  templateNo: string
  name: string
  instrumentType: string
  applyScope: string
  cycleMonths: number
  sdr: number | null
  tplVersion: number
}

export interface CheckRecordRow extends LedgerRow {
  checkNo: string
  instrumentNo: string
  instrumentName: string
  templateName: string
  checkDate: string
  nextDate: string
  paramName: string
  measuredValue: number | null
  referenceValue: number | null
  sdr: number | null
  deviationRatio: number | null
  result: string
  resultText: string
  deviationStatus: string
  deviationAction: string
  handler: string
  closeDate: string
}

export interface UncertaintyComponentRow {
  id?: number
  name: string
  source: string
  type: string
  distribution: string
  compValue: number
  divisor: number
  sensitivity: number
  stdU?: number | null
  contribution?: number | null
  freedom?: number | null
  remark?: string
}

export interface UncertaintyRow extends LedgerRow {
  recordNo: string
  instrumentNo: string
  instrumentName: string
  parameter: string
  method: string
  measureRange: string
  measuredValue: string
  unit: string
  uc: number | null
  expandedU: number | null
  coverageFactor: number
  confidence: string
  relativeU: number | null
  evalDate: string
  evaluator: string
  reviewer: string
  components: UncertaintyComponentRow[]
}

export interface CrmBatchRow extends LedgerRow {
  batchNo: string
  materialName: string
  level: string
  expiryDate: string
  days: number | null
  expiryLevel: string
  stockQty: number
  unit: string
  minStock: number
  lowStock: boolean
}

export interface CrmIssueRow extends LedgerRow {
  issueNo: string
  batchNo: string
  materialName: string
  qty: number
  unit: string
  usedBy: string
  issueDate: string
  reviewStatusText: string
  reviewer: string
  stockBefore: number | null
  stockAfter: number | null
}

export interface TraceNodeRow {
  id: number
  nodeType: string
  nodeTypeText: string
  level: number
  code: string
  name: string
  orgType: string
  cnasNo: string
  validTo: string
  enabled: boolean
}

export interface TraceEdgeRow {
  id: number
  fromNodeId: number
  toNodeId: number
  certNo: string
  calDate: string
  validTo: string
  primaryEdge: boolean
}

/* ---------------- 资源总控（0.47.0） ---------------- */

export interface ResourceRow {
  id: number
  code: string
  legacyCode: string
  name: string
  objectType: string
  legacyType: string
  source: string
  categoryCode: string
  categoryName: string
  subCategoryCode: string
  subCategoryName: string
  gateCode: string
  gateName: string
  companyCode: string
  deptId: number | null
  deptName: string
  siteCode: string
  location: string
  custodianId: number | null
  custodianName: string
  status: string
  metrologyRequired: boolean
  metrologyStatus: string
  lastCalibrationDate: string
  nextCalibrationDate: string
  originalValue: number | null
  netValue: number | null
  purchaseDate: string
  enableDate: string
  instruments: number
  events: number
  remark: string
  version: number
  createTime: string
  updateTime: string
}

export interface ResourceEventRow {
  id: number
  eventType: string
  refType: string
  refNo: string
  summary: string
  detail: string
  operatorName: string
  createTime: string
}

export interface ResourceInstrumentRow {
  id: number
  instrumentNo: string
  instrumentName: string
  status: string
  nextDate: string
}

export interface ResourceCategoryRow {
  id: number
  fullCode: string
  gateCode: string
  gateName: string
  midCode: string
  midName: string
  subCode: string
  subName: string
  deptName: string
  meter: string
  status: string
}

/* ---------------- 资源扫码盘点 / 标签（0.48.0） ---------------- */

export interface ResourceCheckRow extends LedgerRow {
  checkNo: string
  name: string
  scopeType: string
  scopeValue: string
  planDate: string
  totalLines: number
  foundLines: number
  missingLines: number
  extraLines: number
  ownerId: number | null
  ownerName: string
  doneDate: string
  remark: string
}

export interface ResourceCheckItemRow {
  id: number
  checkId: number
  lineNo: number
  resourceId: number
  resourceCode: string
  resourceName: string
  objectType: string
  deptName: string
  location: string
  expectedStatus: string
  result: string
  resultText: string
  scannedAt: string
  scannedBy: string
  scannedCode: string
  remark: string
}

export interface ResourceCheckSummary {
  total: number
  found: number
  missing: number
  extra: number
  pending: number
}

export interface ResourceScanItemResult {
  item: ResourceCheckItemRow
  duplicate: boolean
  summary: ResourceCheckSummary
}

export interface ResourceLatestCert {
  id: number
  certNo: string
  version: number
  conclusion: string
  agencyName: string
  issueDate: string
  validTo: string
  uncertainty: string
}

export interface ResourceScanSummary {
  scannedCode: string
  aliasOf: string
  resource: ResourceRow
  instruments: ResourceInstrumentRow[]
  latestCert: ResourceLatestCert | null
}

/* ---------------- 资产合规（0.47.0） ---------------- */

export interface DetectionTaskRow extends LedgerRow {
  taskNo: string
  resourceId: number | null
  resourceCode: string
  resourceName: string
  project: string
  paramScope: string
  startedAt: string
  endedAt: string
  reportNo: string
  blockReason: string
  createdByName: string
}

export interface ImpactTraceItemRow {
  id: number
  reportNo: string
  taskNo: string
  decision: string
  remark: string
}

export interface ImpactTraceRow extends LedgerRow {
  traceNo: string
  resourceId: number | null
  resourceCode: string
  resourceName: string
  sourceType: string
  sourceRef: string
  windowFrom: string
  windowTo: string
  owner: string
  conclusion: string
  affectedReports: string
  items: ImpactTraceItemRow[]
}

export interface InstallRecordRow extends LedgerRow {
  installNo: string
  resourceCode: string
  resourceName: string
  stage: string
  planDate: string
  executeDate: string
  reportNo: string
  executedBy: string
  reviewedBy: string
}

export interface ModificationOrderRow extends LedgerRow {
  modNo: string
  resourceCode: string
  resourceName: string
  reason: string
  planDate: string
  completeDate: string
  approver: string
}
