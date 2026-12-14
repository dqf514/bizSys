"""对外免登录的访客自助预约路由（前缀 `/public/visit`，0.44.0）。

**没有任何 `Depends(get_current_user)`** —— 微信里点开就能填。安全靠四层：

1. **限流**（`core/ratelimit.py`，按 `client_ip(request)` 真实 IP）：提交 / 查询换令牌
   是 IP + 标识双维计数，单位联想与区域列表只给很宽的 IP 桶；
2. **不提供按 id 访问**：单据只认 `public_token`（`secrets.token_urlsafe(24)`）；
3. **被访人不提供下拉**：手填姓名 + 服务端校验，**且只在带完整表单的提交里校验**
   （不做独立的「校验被访人」端点，那等于员工存在性探测接口）；
4. **出参白名单**：见 `visitor/public_service.py` 模块 docstring。

**不要**把 `visitor/router.py::_out_visit` 或 `GET /portal/hosts` 的出参接到这里。
"""

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response
from sqlalchemy.orm import Session

from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.ratelimit import guard, limit_by_ip
from app.core.route import EnvelopeRoute
from app.modules.visitor import public_service as psvc
from app.modules.visitor import schemas as S

router = APIRouter(prefix="/public/visit", tags=["visitor-public"], route_class=EnvelopeRoute)


def _base_url(request: Request) -> str:
    """二维码短链的站点根地址：配置优先，否则取请求来源（与门户同口径）。"""
    from app.core.config import settings

    if settings.portal_base_url:
        return settings.portal_base_url
    return str(request.base_url).rstrip("/")


# ---------------- 选项数据 ----------------


@router.get("/companies", dependencies=[Depends(limit_by_ip("visit_company", 30, 60))])
def companies(q: str = Query("", max_length=32), db: Session = Depends(get_db)):
    """往来单位联想 —— **只回名称**（≥2 字符才查，≤10 条，不分页不给总数）。"""
    return {"items": psvc.company_options(db, q)}


@router.get("/zones", dependencies=[Depends(limit_by_ip("visit_zone", 60, 60))])
def zones(db: Session = Depends(get_db)):
    """可申请区域（仅启用）。"""
    return {"items": psvc.zone_options(db)}


@router.get("/invite", dependencies=[Depends(limit_by_ip("visit_invite", 30, 60))])
def invite(token: str = Query("", max_length=200), db: Session = Depends(get_db)):
    """员工邀请链接的预填数据 —— 只回被访人姓名与部门。"""
    return psvc.invite_info(db, token)


# ---------------- 提交 ----------------


@router.post("/apply", status_code=201)
def apply_visit(body: S.PublicVisitIn, request: Request, db: Session = Depends(get_db)):
    """提交预约 → 发起审批（被访人在线审批）。"""
    guard(
        "visit_apply",
        ip=client_ip(request),
        account=body.phone,
        limit_ip=5,
        limit_account=3,
        window_sec=600,
        message="提交过于频繁，请 10 分钟后再试",
    )
    data = psvc.apply(db, body, ip=client_ip(request))
    db.commit()
    return data


# ---------------- 查询 / 取消 ----------------


@router.post("/lookup")
def lookup(body: S.PublicLookupIn, request: Request, db: Session = Depends(get_db)):
    """凭「单号 + 手机号」换查询令牌（未命中与手机号不符一律 98015，防单号枚举）。"""
    guard(
        "visit_lookup",
        ip=client_ip(request),
        account=body.visit_no,
        limit_ip=5,
        limit_account=5,
        window_sec=600,
        message="查询过于频繁，请 10 分钟后再试",
    )
    data = psvc.lookup(db, body.visit_no, body.phone)
    db.commit()  # 老单据可能就地补了 public_token
    return data


@router.get("/my", dependencies=[Depends(limit_by_ip("visit_my", 60, 60))])
def my_visit(token: str = Query("", max_length=128), db: Session = Depends(get_db)):
    """凭令牌查预约进度 / 通行凭证。"""
    return psvc.my(db, token)


@router.post("/cancel", dependencies=[Depends(limit_by_ip("visit_cancel", 10, 60))])
def cancel_visit(
    body: S.PublicCancelIn,
    request: Request,
    token: str = Query("", max_length=128),
    db: Session = Depends(get_db),
):
    """访客自助取消（同时撤回审批实例，被访人待办随之消失）。"""
    data = psvc.cancel(db, token, body.remark, ip=client_ip(request))
    db.commit()
    return data


@router.get("/qr", dependencies=[Depends(limit_by_ip("visit_qr", 60, 60))])
def credential_qr(request: Request, token: str = Query("", max_length=128), db: Session = Depends(get_db)):
    """通行凭证二维码（SVG）。非 JSON 媒体类型 → 不被信封包裹，前端走 blob。"""
    svg = psvc.credential_qr(db, token, _base_url(request))
    return Response(content=svg, media_type="image/svg+xml")
