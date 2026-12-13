"""模型中心平台层服务（跨域只读聚合，**不 commit**）。

0.34.0 只放平台自检与状态机清单；BI / 数据质量 / 调度扫描在后续批次（0.38.0 / 0.39.0）
按需扩展，但**口径不变**：这里只做聚合与诊断，业务规则留在各域 service。
"""

from __future__ import annotations

from app.common.transitions import flow_states, registered_flows
from app.modules.modelcenter import status_canon
from app.modules.modelcenter.schemas import PingOut


def ping() -> dict:
    """平台自检：状态机与词表是否装配到位（给运维 / 冒烟用，不含任何业务数据）。"""
    flows = registered_flows()
    labels = status_canon.canon_labels()
    return PingOut(
        status="up",
        flow_count=len(flows),
        state_label_count=sum(len(v) for v in labels.values()),
    ).model_dump(by_alias=True)


def flows_out() -> list[dict]:
    """已注册状态机清单（诊断用）：code / 单据 / 模型 / 状态 / 边。"""
    out: list[dict] = []
    labels = status_canon.canon_labels()
    for fl in registered_flows():
        out.append(
            {
                "code": fl.code,
                "label": fl.label,
                "model": fl.model,
                "field": fl.field,
                "states": [{"code": s, "label": labels.get(fl.code, {}).get(s, "")} for s in flow_states(fl)],
                "edges": [
                    {
                        "action": e.action,
                        "from": e.src,
                        "to": e.dst,
                        "perm": e.perm,
                        "needFields": list(e.need),
                        "label": e.label,
                    }
                    for e in fl.edges
                ],
            }
        )
    return out
