"""空审批人 fail-closed（FB202612160001，P0 安全整改，0.58.1）。

覆盖：
- 流程定义 ``approverEmptyAction=block`` 时，组织/ROLE/FORM 节点解析不到审批人 → 70007 阻断；
- 未配置 block 时保持既有 auto_approve 放行（向后兼容）；
- 静默跳过路径（USER/ROLE 解析为 0 人）现在必须留 auto_pass 时间线（可审计）；
- 抄送节点不受 block 约束；
- OA 数值字段 props.min/max 服务端强制校验（吊装物重量 -2 吨类问题）；
- 作业申请种子对已存在模板的安全底线修复（补字段 / 补 block / 补绑定）。
"""

from __future__ import annotations

import json
import uuid

import pytest
from sqlalchemy import select

from app.core import response as R
from app.core.exceptions import BizException
from app.core.security import hash_password
from app.modules.admin.models import UserDept
from app.modules.approval import service
from app.modules.approval.models import ApprovalDefinition, ApprovalRecord
from app.modules.auth.models import User
from app.modules.oa import service as oa_svc
from app.modules.oa.models import OaForm
from app.modules.oa.schemas import FormFieldIn
from app.seeds.work_apply_forms import GENERAL_OPTIONS, WORK_APPLY_TEMPLATES, import_work_apply_forms


def _uniq(prefix: str) -> str:
    return f"{prefix}{uuid.uuid4().hex[:6]}"


def _biz_id() -> int:
    return uuid.uuid4().int % 10**9 + 10**9


def _mk_user(db, username: str) -> User:
    u = User(username=username, password_hash=hash_password("Test@123456!"), name=username, status="enabled")
    db.add(u)
    db.flush()
    return u


def _mk_dept(db, code: str):
    from app.modules.admin.models import Dept

    d = Dept(name=f"部门{code}", code=code)
    db.add(d)
    db.flush()
    return d


def _mk_member(db, user: User, dept, is_primary=0, is_leader=0) -> UserDept:
    m = UserDept(user_id=user.id, dept_id=dept.id, is_primary=is_primary, is_leader=is_leader)
    db.add(m)
    db.flush()
    return m


def _mk_definition(db, code: str, nodes: list[dict], options: dict | None = None) -> ApprovalDefinition:
    d = ApprovalDefinition(
        code=code,
        name=code,
        biz_type="oa_block_test",
        options=json.dumps(options, ensure_ascii=False) if options is not None else None,
    )
    db.add(d)
    db.flush()
    from app.modules.approval.models import ApprovalNode

    for n in nodes:
        db.add(
            ApprovalNode(
                definition_id=d.id,
                seq=n["seq"],
                node_name=n.get("name", f"节点{n['seq']}"),
                node_type=n.get("node_type", "approval"),
                sign_mode=n.get("sign_mode", "or"),
                approver_type=n.get("approver_type", "USER"),
                approver_value=n.get("approver_value", ""),
            )
        )
    db.flush()
    return d


def _start(db, code: str, initiator: User):
    return service.start(
        db, biz_type="oa_block_test", biz_id=_biz_id(), definition_code=code, title="t", initiator=initiator
    )


def _actions(db, instance_id: int) -> list[str]:
    return list(
        db.scalars(
            select(ApprovalRecord.action)
            .where(ApprovalRecord.instance_id == instance_id, ApprovalRecord.deleted == 0)
            .order_by(ApprovalRecord.id)
        ).all()
    )


# ---------------- block 策略：阻断 ----------------


def test_block_org_node_no_leader(db):
    """block 策略 + 部门无负责人 → 70007 阻断，绝不 0 秒自动通过（P0 事故场景）。"""
    dept = _mk_dept(db, _uniq("B"))
    initiator = _mk_user(db, _uniq("u_init"))
    _mk_member(db, initiator, dept, is_primary=1)  # 主部门无负责人
    d = _mk_definition(
        db,
        _uniq("flow_"),
        [{"seq": 1, "name": "部门负责人审批", "approver_type": "DEPT_LEADER", "approver_value": "no_such_role"}],
        options={"approverEmptyAction": "block"},
    )
    with pytest.raises(BizException) as ei:
        _start(db, d.code, initiator)
    assert ei.value.code == R.APPROVAL_NO_APPROVER == 70007
    db.rollback()


def test_block_role_node_empty(db):
    """block 策略 + ROLE 解析 0 人（此前静默跳过的路径）→ 同样阻断。"""
    initiator = _mk_user(db, _uniq("u_init"))
    d = _mk_definition(
        db,
        _uniq("flow_"),
        [{"seq": 1, "name": "安全员审核", "approver_type": "ROLE", "approver_value": "no_such_role"}],
        options={"approverEmptyAction": "block"},
    )
    with pytest.raises(BizException) as ei:
        _start(db, d.code, initiator)
    assert ei.value.code == R.APPROVAL_NO_APPROVER
    db.rollback()


def test_block_does_not_affect_cc(db):
    """抄送节点解析不到人只跳过，不触发 block（抄送不是审批）。"""
    initiator = _mk_user(db, _uniq("u_init"))
    approver = _mk_user(db, _uniq("u_appr"))
    d = _mk_definition(
        db,
        _uniq("flow_"),
        [
            {"seq": 1, "node_type": "cc", "approver_type": "ROLE", "approver_value": "no_such_role"},
            {"seq": 2, "approver_type": "USER", "approver_value": str(approver.id)},
        ],
        options={"approverEmptyAction": "block"},
    )
    inst = _start(db, d.code, initiator)
    db.flush()
    assert inst.status == "running" and inst.current_seq == 2
    db.rollback()


def test_block_not_configured_keeps_auto_pass(db):
    """未配置 block → 保持既有 auto_pass 放行（向后兼容，E1 口径不变）。"""
    dept = _mk_dept(db, _uniq("B"))
    initiator = _mk_user(db, _uniq("u_init"))
    _mk_member(db, initiator, dept, is_primary=1)
    d = _mk_definition(
        db,
        _uniq("flow_"),
        [{"seq": 1, "approver_type": "DEPT_LEADER", "approver_value": "no_such_role"}],
    )
    inst = _start(db, d.code, initiator)
    db.flush()
    assert inst.status == "approved"  # 唯一节点 auto_pass → 直通（旧行为）
    db.rollback()


def test_empty_role_node_records_auto_pass(db):
    """USER/ROLE 解析 0 人的静默跳过现在必须留 auto_pass 时间线（放行可审计）。"""
    initiator = _mk_user(db, _uniq("u_init"))
    d = _mk_definition(
        db,
        _uniq("flow_"),
        [
            {"seq": 1, "approver_type": "ROLE", "approver_value": "no_such_role"},
            {"seq": 2, "approver_type": "USER", "approver_value": str(_mk_user(db, _uniq("u_end")).id)},
        ],
    )
    inst = _start(db, d.code, initiator)
    db.flush()
    assert inst.status == "running" and inst.current_seq == 2
    assert "auto_pass" in _actions(db, inst.id)
    db.rollback()


# ---------------- OA 数值边界（props.min/max） ----------------


def _field(key: str, ftype: str = "number", **props) -> FormFieldIn:
    return FormFieldIn(key=key, label=key, type=ftype, required=True, props=dict(props))


def test_number_min_rejects_negative():
    """FB202612160001：吊装物重量 -2 必须被服务端拒绝（此前静默入库）。"""
    f = _field("load_weight", min=0.01)
    with pytest.raises(BizException) as ei:
        oa_svc.validate_data([f], {"load_weight": -2})
    assert ei.value.code == R.OA_DATA_INVALID
    assert "不能小于" in (ei.value.message or "")


def test_number_without_props_unchanged():
    """未声明 props 的数字字段行为不变（负数不拦，向后兼容）。"""
    f = _field("plain_num")
    oa_svc.validate_data([f], {"plain_num": -5})  # 不抛异常


def test_number_max_and_valid():
    f = _field("qty", min=1, max=100)
    oa_svc.validate_data([f], {"qty": 50})
    with pytest.raises(BizException):
        oa_svc.validate_data([f], {"qty": 101})
    with pytest.raises(BizException):
        oa_svc.validate_data([f], {"qty": 0})


# ---------------- 种子安全底线修复 ----------------


def test_seed_repairs_existing_form(db):
    """已存在模板：补缺失字段 + 合并 props.min + 补 block 选项 + 修绑定（FB202612160001）。

    测试库经幂等种子已有 work_apply_lifting 模板 —— 直接把它改回「生产漂移」形态
    （旧版 schema 缺字段、未绑流程），跑导入验证修复；测试末尾 rollback 不污染共享库。
    """
    key = "work_apply_lifting"
    assert any(t["key"] == key for t in WORK_APPLY_TEMPLATES), "种子应含吊装作业模板"
    form = db.scalar(select(OaForm).where(OaForm.key == key, OaForm.deleted == 0).limit(1))
    assert form is not None, "测试库应经种子已有作业申请模板"
    # 模拟生产漂移：旧版 schema（缺 lifting_equipment/load_weight/crane_operator），未绑流程
    legacy_fields = [
        {"key": "applicant", "label": "申请人", "type": "user", "required": True},
        {"key": "work_dept", "label": "作业部门", "type": "text", "required": True},
        {"key": "legacy_extra", "label": "运营期自定义字段", "type": "text", "required": False},
    ]
    original_schema = form.schema_json
    form.schema_json = json.dumps({"fields": legacy_fields}, ensure_ascii=False)
    form.flow_definition_id = None
    db.flush()

    stats = import_work_apply_forms(db)
    db.flush()

    repaired = stats.get("repaired", {}).get(key, [])
    assert repaired, f"应触发修复，实际 {stats}"
    schema = json.loads(form.schema_json)
    keys = {f["key"] for f in schema["fields"]}
    for needed in ("lifting_equipment", "load_weight", "crane_operator", "safety_measure", "emergency_phone"):
        assert needed in keys, f"缺失字段未补齐：{needed}"
    assert "legacy_extra" in keys, "运营期新增字段不得被删除"
    lw = next(f for f in schema["fields"] if f["key"] == "load_weight")
    assert lw.get("props", {}).get("min") == 0.01
    # 流程定义已绑定且带 block 策略
    assert form.flow_definition_id
    definition = db.get(ApprovalDefinition, form.flow_definition_id)
    opts = json.loads(definition.options or "{}")
    assert opts.get("approverEmptyAction") == "block"
    assert opts.get("handlerEmptyAction") == "block"
    # GENERAL_OPTIONS 本体带 block（新装环境一致）
    assert GENERAL_OPTIONS.get("approverEmptyAction") == "block"
    # 幂等：再跑一次无新增修复项
    stats2 = import_work_apply_forms(db)
    assert key not in stats2.get("repaired", {})
    # 还原现场（rollback 兜底之外显式恢复，避免影响同库其它用例）
    form.schema_json = original_schema
    db.rollback()
