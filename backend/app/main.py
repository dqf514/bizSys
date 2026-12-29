"""FastAPI 应用入口。"""

import logging
import re
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import PlainTextResponse

from app.core import reqctx
from app.core import response as R
from app.core.client_ip import client_ip
from app.core.config import settings
from app.core.deps import require_perm
from app.core.exceptions import register_exception_handlers
from app.core.observability import configure_logging
from app.core.observability import registry as metrics_registry

configure_logging()

logger = logging.getLogger("bizsys.http")

# 客户端可传入的 trace id 格式：16~32 位十六进制（与 sys_audit_log.trace_id VARCHAR(32) 对齐）
_TRACE_ID_RE = re.compile(r"[0-9a-f]{16,32}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    # 启动时可做探活/预热；迁移与种子走 alembic / scripts
    from app.modules.approval import scheduler as approval_scheduler
    from app.modules.asset import metrology_scheduler
    from app.modules.integration import worker as intg_worker
    from app.modules.maintenance import scheduler as backup_scheduler
    from app.modules.modelcenter import scheduler as mc_scheduler
    from app.modules.recycle import scheduler as recycle_scheduler

    backup_scheduler.start()
    # 模型中心每日扫描（0.39.0）：独立调度器，失败不影响主服务（start 内部吞异常）
    mc_scheduler.start()
    # 资产计量每日任务（0.45.0）：计划逾期 + 超期自动停用
    metrology_scheduler.start()
    # 回收站超期自动清理（0.53.0）：只有过了保留期（30/90/180 天）的条目才会被移除
    recycle_scheduler.start()
    # 审批 SLA 每日扫描（0.62.0）：超时提醒 + 升级通知（FB202612170001 §2.5）
    approval_scheduler.start()
    intg_worker.start()
    try:
        yield
    finally:
        intg_worker.shutdown()
        approval_scheduler.shutdown()
        recycle_scheduler.shutdown()
        metrology_scheduler.shutdown()
        mc_scheduler.shutdown()
        backup_scheduler.shutdown()


app = FastAPI(
    title="bizSys API",
    version=settings.app_version,
    docs_url="/docs" if settings.is_dev else None,
    openapi_url="/openapi.json" if settings.is_dev else None,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def dry_run_middleware(request: Request, call_next):
    """删除预演（0.53.0）：`DELETE ?dry_run=1` → `recycle.soft_delete` 只评估影响、不删。

    前端「删除」按钮先发一次预演拿到关联影响清单，弹警告后再真删。
    """
    from app.common import impact as impact_mod

    token = None
    if request.method == "DELETE" and str(request.query_params.get("dry_run") or "").lower() in ("1", "true"):
        token = impact_mod.DRY_RUN.set(True)
    try:
        return await call_next(request)
    finally:
        if token is not None:
            impact_mod.DRY_RUN.reset(token)


@app.middleware("http")
async def observability_middleware(request: Request, call_next):
    """请求耗时统计与慢请求日志：/health 探针不计入均值避免刷高基线。"""
    path = request.url.path
    if path == "/api/v1/health":
        return await call_next(request)
    started = time.perf_counter()
    metrics_registry.inc_in_flight(1)
    status_code = 500
    try:
        response = await call_next(request)
        status_code = response.status_code
        return response
    finally:
        metrics_registry.inc_in_flight(-1)
        elapsed_ms = (time.perf_counter() - started) * 1000
        route_obj = request.scope.get("route")
        route_path = getattr(route_obj, "path", None) or path[:80]
        metrics_registry.record(request.method, route_path, status_code, elapsed_ms)
        if elapsed_ms >= settings.slow_request_ms:
            logger.warning(
                "slow request %s %s status=%s duration_ms=%.1f trace_id=%s",
                request.method,
                route_path,
                status_code,
                elapsed_ms,
                getattr(request.state, "trace_id", ""),
            )


@app.middleware("http")
async def trace_middleware(request: Request, call_next):
    # trace id 只接受服务端格式（16~32 位十六进制）。此前无条件采信客户端
    # X-Trace-Id：① 可伪造审计链 trace_id，破坏 C1 取证可归因性；
    # ② 传 >32 字符会让 sys_audit_log.trace_id VARCHAR(32) 抛 DataError，
    #    任意客户端都能主动触发审计写失败 → 业务 500 + 证据缺口。
    incoming = request.headers.get("X-Trace-Id") or ""
    trace_id = incoming if _TRACE_ID_RE.fullmatch(incoming) else uuid.uuid4().hex[:16]
    request.state.trace_id = trace_id
    # 合规取证上下文（B9）：审计链需要自动带上终端 / IP，不必改 280+ 个 record() 调用点
    ctx_token = reqctx.set_context(
        reqctx.RequestContext(
            trace_id=trace_id,
            ip=client_ip(request),
            user_agent=(request.headers.get("user-agent") or "")[:255],
        )
    )
    try:
        response = await call_next(request)
    finally:
        reqctx.reset_context(ctx_token)
    response.headers["X-Trace-Id"] = trace_id
    return response


@app.middleware("http")
async def api_key_log_middleware(request: Request, call_next):
    """API Key 调用历史（0.54.0）：只对带 X-API-Key 的请求记日志，失败不影响主响应。"""
    started = time.perf_counter()
    response = await call_next(request)
    ctx = getattr(request.state, "api_key_ctx", None)
    if ctx:
        try:
            from app.modules.admin import api_keys as api_key_mod

            api_key_mod.log_call(
                request,
                ctx,
                response.status_code,
                int((time.perf_counter() - started) * 1000),
            )
        except Exception as exc:  # noqa: BLE001 —— 调用日志尽力而为，不阻断业务
            logging.getLogger("bizsys.api_key").warning("api key log failed: %s", exc.__class__.__name__)
    return response


# 统一响应信封（必须在注册路由前设置，对后续 add/include 的路由生效）
from app.core.route import EnvelopeRoute  # noqa: E402

app.router.route_class = EnvelopeRoute


@app.get("/api/v1/health")
def health():
    """存活探针（免鉴权）。

    **P2 加固**：旧实现把 DB / Redis 的连通细节（`ok` / `error: OperationalError`）
    连同**版本号**一起回给任何匿名调用者 —— 攻击者据此可以：
    ① 精确指纹当前版本（对照公开 CVE / 已知弱点）；
    ② 判断后端依赖是否降级（挑故障窗口下手）；
    ③ 通过错误类名反推 DB 驱动与拓扑。

    现在免鉴权端点**只回 `status`**（`up` / `degraded`，保持探针语义不变）。
    细节（db / redis / version）移到需要登录的 `GET /api/v1/health/detail`。
    """
    ok = True
    try:
        from sqlalchemy import text

        from app.core.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
    except Exception as exc:  # noqa: BLE001
        ok = False
        logging.getLogger("bizsys.health").warning("health: db 不可用（%s）", exc.__class__.__name__)
    try:
        from app.core.redis import get_redis

        get_redis().ping()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("bizsys.health").warning("health: redis 不可用（%s）", exc.__class__.__name__)
    return R.ok({"status": "up" if ok else "degraded"})


@app.get("/api/v1/health/detail")
def health_detail(user=Depends(require_perm("admin:setting:list"))):
    """依赖连通细节 + 版本号（**需 `admin:setting:list`**，供运维 / 监控使用）。

    权限码不能只挂「登录」：版本号 + DB/Redis 连通性是给运维看的，
    任何登录用户都能读到属于不必要的信息暴露。
    """
    data = {"status": "up", "version": app.version, "db": "unknown", "redis": "unknown"}
    try:
        from sqlalchemy import text

        from app.core.db import engine

        with engine.connect() as conn:
            conn.execute(text("SELECT 1"))
        data["db"] = "ok"
    except Exception as exc:  # noqa: BLE001
        data["db"] = f"error: {exc.__class__.__name__}"
    try:
        from app.core.redis import get_redis

        get_redis().ping()
        data["redis"] = "ok"
    except Exception as exc:  # noqa: BLE001
        data["redis"] = f"error: {exc.__class__.__name__}"
    data["status"] = "up" if data["db"] == "ok" else "degraded"
    return R.ok(data)


@app.get("/api/v1/metrics/runtime")
def metrics_runtime(format: str = "json", user=Depends(require_perm("admin:setting:list"))):
    """进程运行指标（需 `admin:setting:list`）：请求数/状态类别/慢请求/Top 慢路由/连接池占用。

    `format=prometheus` 返回 Prometheus 文本暴露格式，供抓取器定时拉取。
    """
    if format == "prometheus":
        return PlainTextResponse(metrics_registry.prometheus_text(), media_type="text/plain")
    return R.ok(metrics_registry.snapshot())


register_exception_handlers(app)

# --- 路由注册（按模块递增挂载） ---
from app.modules.admin.api_key_router import router as admin_api_key_router  # noqa: E402
from app.modules.admin.router import router as admin_router  # noqa: E402
from app.modules.aicenter.router import cap_router as ai_cap_router  # noqa: E402
from app.modules.aicenter.router import router as aicenter_router  # noqa: E402
from app.modules.approval.router import router as approval_router  # noqa: E402
from app.modules.asset.bom_router import router as asset_bom_router  # noqa: E402  BOM 物料清单（B4）
from app.modules.asset.compliance_router import compliance_router  # noqa: E402  资产合规（0.47.0）
from app.modules.asset.equipment_router import equipment_router  # noqa: E402  设备台账/能耗/预警（B6）
from app.modules.asset.finance_router import router as asset_finance_router  # noqa: E402
from app.modules.asset.maint_router import maint_router  # noqa: E402  资产运维六台账（0.37.0）
from app.modules.asset.metrology_router import metrology_router  # noqa: E402  计量与校准（0.45.0）
from app.modules.asset.resource_check_router import resource_check_router  # noqa: E402  资源扫码盘点（0.48.0）
from app.modules.asset.resource_router import resource_router  # noqa: E402  资源总控（0.47.0）
from app.modules.asset.router import router as asset_router  # noqa: E402
from app.modules.auth.router import router as auth_router  # noqa: E402
from app.modules.auth.wecom import router as wecom_router  # noqa: E402
from app.modules.contract.router import router as contract_router  # noqa: E402
from app.modules.crm.router import router as crm_router  # noqa: E402
from app.modules.crm.selfservice_router import router as crm_self_router  # noqa: E402  客户自助体系（B2）
from app.modules.crm.supplier_router import router as crm_supplier_router  # noqa: E402
from app.modules.digitalasset.router import router as digitalasset_router  # noqa: E402  数模资产与 CAM（0.36.0）
from app.modules.ehs.router import router as ehs_router  # noqa: E402  EHS 环境/危化/能耗/销毁（0.38.0）
from app.modules.feedback.router import router as feedback_router  # noqa: E402  用户反馈 BBS（B13）
from app.modules.finance.revenue_router import router as revenue_router  # noqa: E402  营收看板（B7）
from app.modules.finance.router import router as finance_router  # noqa: E402
from app.modules.hr.authorization_router import router as hr_auth_router  # noqa: E402  人员授权台账（B9-C3）
from app.modules.hr.employee_router import router as hr_emp_router  # noqa: E402  员工主数据（B10-1）
from app.modules.hr.employment_router import router as hr_employment_router  # noqa: E402  人事事务/代理（B10-1）
from app.modules.hr.org_router import router as hr_org_router  # noqa: E402  组织架构/岗位（B10-1）
from app.modules.hr.router import router as hr_router  # noqa: E402
from app.modules.hr.training_router import router as hr_training_router  # noqa: E402
from app.modules.integration import notifier as _todo_notifier  # noqa: E402,F401 通知通道（F5 订阅见 wiring）
from app.modules.integration.router import router as integration_router  # noqa: E402  集成适配（0.38.0）
from app.modules.knowledge.filehub_router import router as knowledge_filehub_router  # noqa: E402  知识与文档中心（B11）
from app.modules.knowledge.router import router as knowledge_router  # noqa: E402
from app.modules.maintenance.router import router as maintenance_router  # noqa: E402
from app.modules.mes.router import router as mes_router  # noqa: E402  MES 执行（0.36.0）
from app.modules.modelcenter.router import router as modelcenter_router  # noqa: E402  模型中心平台层（0.34.0）
from app.modules.oa.router import router as oa_router  # noqa: E402  OA 审批流程（F5 订阅由 wiring.install 装配）
from app.modules.oa.workapply_router import router as oa_workapply_router  # noqa: E402  作业申请流程（B8）
from app.modules.portal.experience_router import router as portal_exp_router  # noqa: E402  门户对外能力（F6）
from app.modules.portal.router import router as portal_router  # noqa: E402  合作方门户（独立认证）
from app.modules.portal.supplier_router import router as portal_supplier_router  # noqa: E402
from app.modules.portal.visit_router import router as portal_visit_router  # noqa: E402  门户访客预约（F6）
from app.modules.procurement.router import router as procurement_router  # noqa: E402  采购审批（F5 订阅见 wiring）
from app.modules.procurement.tender_router import router as tender_router  # noqa: E402
from app.modules.production.capacity_router import capacity_router  # noqa: E402  产能利用率看板（B7）
from app.modules.production.router import router as production_router  # noqa: E402  生产排程（B5）
from app.modules.project.center_router import project_center_router  # noqa: E402  模型中心·项目中心（0.51.0）
from app.modules.project.closure_router import router as project_closure_router  # noqa: E402  结项（0.35.0）
from app.modules.project.cost_router import router as project_cost_router  # noqa: E402  成本归集（0.35.0）
from app.modules.project.quote_router import router as project_quote_router  # noqa: E402  报价/费率卡/模板（0.34.0）
from app.modules.project.review_router import router as project_review_router  # noqa: E402  评审/意见（0.35.0）
from app.modules.project.router import router as project_router  # noqa: E402  项目与甘特（B5）
from app.modules.project.shipment_ext_router import router as project_shipment_ext_router  # noqa: E402
from app.modules.project.shipment_router import router as project_shipment_router  # noqa: E402  项目发运（0.38.0）
from app.modules.project.wbs_router import router as project_wbs_router  # noqa: E402  套用模板/进度/自动单据（0.35.0）
from app.modules.quality.router import router as quality_router  # noqa: E402  质量体系（0.37.0）
from app.modules.recycle.router import router as recycle_router  # noqa: E402  全站回收站（B11）
from app.modules.report.router import router as report_router  # noqa: E402
from app.modules.safety.router import router as safety_router  # noqa: E402  安全巡检管理（B8）
from app.modules.sales.router import router as sales_router  # noqa: E402  报价审批（F5 订阅由 wiring.install 装配）
from app.modules.settings.router import public_router  # noqa: E402
from app.modules.settings.router import router as settings_router  # noqa: E402
from app.modules.task.entrust_router import router as task_entrust_router  # noqa: E402  在线任务委托（B2）
from app.modules.task.process_router import router as task_process_router  # noqa: E402  工序/分配/追溯（B5）
from app.modules.task.router import router as task_router  # noqa: E402
from app.modules.task.sample_lifecycle_router import router as task_sample_lifecycle_router  # noqa: E402
from app.modules.task.subcontract_router import router as task_subcontract_router  # noqa: E402
from app.modules.visitor.freight_public_router import router as freight_public_router  # noqa: E402  免登录货运登记
from app.modules.visitor.public_router import router as visitor_public_router  # noqa: E402  免登录自助预约
from app.modules.visitor.router import router as visitor_router  # noqa: E402  访客与安全（B3）
from app.modules.workbench.router import router as workbench_router  # noqa: E402  工作台「我今天要做的」（N4）

app.include_router(auth_router, prefix="/api/v1")
app.include_router(wecom_router, prefix="/api/v1")
app.include_router(admin_router, prefix="/api/v1")
app.include_router(admin_api_key_router, prefix="/api/v1")
app.include_router(settings_router, prefix="/api/v1")
app.include_router(public_router, prefix="/api/v1")
app.include_router(approval_router, prefix="/api/v1")
app.include_router(crm_router, prefix="/api/v1")
app.include_router(crm_supplier_router, prefix="/api/v1")
app.include_router(crm_self_router, prefix="/api/v1")
app.include_router(contract_router, prefix="/api/v1")
app.include_router(task_router, prefix="/api/v1")
app.include_router(task_process_router, prefix="/api/v1")
app.include_router(task_entrust_router, prefix="/api/v1")
app.include_router(task_subcontract_router, prefix="/api/v1")
app.include_router(hr_training_router, prefix="/api/v1")
app.include_router(task_sample_lifecycle_router, prefix="/api/v1")
app.include_router(visitor_router, prefix="/api/v1")
app.include_router(visitor_public_router, prefix="/api/v1")
app.include_router(freight_public_router, prefix="/api/v1")
app.include_router(finance_router, prefix="/api/v1")
app.include_router(hr_router, prefix="/api/v1")
app.include_router(hr_auth_router, prefix="/api/v1")
app.include_router(hr_org_router, prefix="/api/v1")
app.include_router(hr_emp_router, prefix="/api/v1")
app.include_router(hr_employment_router, prefix="/api/v1")
app.include_router(report_router, prefix="/api/v1")
app.include_router(sales_router, prefix="/api/v1")
app.include_router(revenue_router, prefix="/api/v1")
app.include_router(aicenter_router, prefix="/api/v1")
app.include_router(ai_cap_router, prefix="/api/v1")
app.include_router(oa_router, prefix="/api/v1")
app.include_router(oa_workapply_router, prefix="/api/v1")
app.include_router(procurement_router, prefix="/api/v1")
app.include_router(tender_router, prefix="/api/v1")
app.include_router(asset_router, prefix="/api/v1")
app.include_router(asset_bom_router, prefix="/api/v1")
app.include_router(asset_finance_router, prefix="/api/v1")
app.include_router(equipment_router, prefix="/api/v1")
app.include_router(portal_router, prefix="/api/v1")
app.include_router(portal_supplier_router, prefix="/api/v1")
app.include_router(portal_visit_router, prefix="/api/v1")
app.include_router(portal_exp_router, prefix="/api/v1")
app.include_router(production_router, prefix="/api/v1")
app.include_router(capacity_router, prefix="/api/v1")
app.include_router(project_router, prefix="/api/v1")
app.include_router(project_quote_router, prefix="/api/v1")
app.include_router(project_wbs_router, prefix="/api/v1")
app.include_router(project_review_router, prefix="/api/v1")
app.include_router(project_cost_router, prefix="/api/v1")
app.include_router(project_closure_router, prefix="/api/v1")
app.include_router(maintenance_router, prefix="/api/v1")
app.include_router(recycle_router, prefix="/api/v1")
app.include_router(knowledge_router, prefix="/api/v1")
app.include_router(knowledge_filehub_router, prefix="/api/v1")
app.include_router(safety_router, prefix="/api/v1")
app.include_router(feedback_router, prefix="/api/v1")
app.include_router(modelcenter_router, prefix="/api/v1")
app.include_router(digitalasset_router, prefix="/api/v1")
app.include_router(mes_router, prefix="/api/v1")
app.include_router(quality_router, prefix="/api/v1")
app.include_router(maint_router, prefix="/api/v1")
app.include_router(metrology_router, prefix="/api/v1")
app.include_router(resource_router, prefix="/api/v1")
app.include_router(resource_check_router, prefix="/api/v1")
app.include_router(project_center_router, prefix="/api/v1")
app.include_router(compliance_router, prefix="/api/v1")
app.include_router(ehs_router, prefix="/api/v1")
app.include_router(project_shipment_router, prefix="/api/v1")
app.include_router(project_shipment_ext_router, prefix="/api/v1")
app.include_router(integration_router, prefix="/api/v1")
app.include_router(workbench_router, prefix="/api/v1")
from app.modules.opsitem.router import router as opsitem_router  # noqa: E402

app.include_router(opsitem_router, prefix="/api/v1")
from app.modules.asset.material_req_router import router as material_req_router  # noqa: E402

app.include_router(material_req_router, prefix="/api/v1")
from app.modules.mes.kitting_ops_router import router as kitting_ops_router  # noqa: E402

app.include_router(kitting_ops_router, prefix="/api/v1")

# F5：流程与事件订阅的**显式装配**。
# 以前各域在 service.py 模块级 subscribe()，靠上面那些 noqa import 才会生效 ——
# 漏一个 import，单据就会永久卡在 approving。现在统一在这里安装，装配失败即启动失败。
from app.modules.approval import wiring  # noqa: E402

wiring.install()


def include(module_router, prefix: str = "/api/v1") -> None:
    app.include_router(module_router, prefix=prefix)
