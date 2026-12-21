"""对外免登录的货运车辆登记（0.87.0，前缀 `/public/freight`）。

公司访客逻辑场景 4：发货人在双墩路大门扫码登记（发货单位 / 运输物品 / 接收人 / 货车车牌）。
与对外访客预约（`public_router.py`）同安全口径：

1. **限流**（`core/ratelimit.py`，按 `client_ip(request)` 真实 IP + 手机号双维）；
2. **不提供按 id 访问**：单据只认 `public_token`（bearer 凭证），或「单号 + 手机号」换令牌
   （未命中与手机号不符一律同一错误，防单号枚举）；
3. **接收人不提供下拉**：手填姓名 + 服务端解析（只在带完整表单的提交里做）；
4. **出参白名单**：`freight.freight_public_out` —— 不回接收人 id / 司机证件 / 内部 id / token 本身。

**不做**：司机证件照片上传（本期只登记证件类型 + 号码，实物留存由门卫执行并登记）。
"""

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.orm import Session

from app.common.audit import record as audit
from app.core.client_ip import client_ip
from app.core.db import get_db
from app.core.ratelimit import guard, limit_by_ip
from app.core.route import EnvelopeRoute
from app.modules.visitor import freight as fsvc
from app.modules.visitor import schemas as S

router = APIRouter(prefix="/public/freight", tags=["visitor-freight-public"], route_class=EnvelopeRoute)


@router.post("/register", status_code=201)
def register_freight(body: S.PublicFreightIn, request: Request, db: Session = Depends(get_db)):
    """发货人提交货运登记 → 通知接收人前来接车。"""
    guard(
        "freight_register",
        ip=client_ip(request),
        account=body.shipper_phone,
        limit_ip=5,
        limit_account=3,
        window_sec=600,
        message="提交过于频繁，请 10 分钟后再试",
    )
    receiver = fsvc.resolve_receiver(db, body.receiver_name, body.receiver_dept)
    row = fsvc.register(db, body, source="wechat", receiver=receiver)
    fsvc.notify_receiver(db, row)
    audit(
        db,
        user_id=None,
        module="visitor",
        action="freight_public_register",
        biz_type="visitor_freight",
        biz_id=row.id,
        # detail 刻意不含手机号 / 证件号（审计表长期留存）
        detail={"freightNo": row.freight_no, "plate": row.plate_no, "receiver": row.receiver_name},
        ip=client_ip(request),
    )
    db.commit()
    return {"freightNo": row.freight_no, "token": row.public_token, "status": row.status}


@router.post("/lookup")
def lookup_freight(body: S.PublicFreightLookupIn, request: Request, db: Session = Depends(get_db)):
    """凭「货运单号 + 手机号」换查询令牌（防枚举：未命中与不符一律 98015）。"""
    guard(
        "freight_lookup",
        ip=client_ip(request),
        account=body.freight_no,
        limit_ip=5,
        limit_account=5,
        window_sec=600,
        message="查询过于频繁，请 10 分钟后再试",
    )
    data = fsvc.lookup(db, body.freight_no, body.phone)
    db.commit()  # 老单据可能就地补了 public_token
    return data


@router.get("/my", dependencies=[Depends(limit_by_ip("freight_my", 60, 60))])
def my_freight(token: str = Query("", max_length=128), db: Session = Depends(get_db)):
    """凭令牌查登记状态（白名单出参）。"""
    row = fsvc.freight_by_token(db, token)
    return fsvc.freight_public_out(row)


@router.post("/cancel", dependencies=[Depends(limit_by_ip("freight_cancel", 10, 60))])
def cancel_freight(body: S.PublicFreightCancelIn, request: Request, db: Session = Depends(get_db)):
    """发货人自助取消（仅接车前）。"""
    row = fsvc.freight_by_token(db, (request.query_params.get("token") or ""))
    fsvc.cancel(db, row, remark=body.remark)
    audit(
        db,
        user_id=None,
        module="visitor",
        action="freight_public_cancel",
        biz_type="visitor_freight",
        biz_id=row.id,
        detail={"freightNo": row.freight_no},
        ip=client_ip(request),
    )
    db.commit()
    return {"status": row.status, "statusText": fsvc.FREIGHT_STATUS_CN.get(row.status, row.status)}
