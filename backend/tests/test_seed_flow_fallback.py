"""超管兜底治理（FB202612150016 #16①）—— 种子节点组织岗位回落与历史兜底节点对齐。

背景：核心流程种子用演示账号（manager1/leader1）落固定人节点，生产不播演示账号 →
节点全部退化成「未找到账号，暂由超管审批」的 ROLE super 兜底。治理口径：

- 演示账号有组织岗位映射（manager1→DEPT_LEADER / leader1→PARENT_DEPT_LEADER）：
  解析不到人时按岗位落节点，并给流程打 `approverEmptyAction=block`
  （组织也解析不到 → 阻断提交 70007，与 FB202612160001 #19 的 fail-closed 同口径）；
- 历史超管兜底节点（带「暂由超管审批」标记）→ 再 seed 时对齐到组织岗位（幂等）；
- 无映射账号（tech1/qa1/hr1 —— 人员授权/人事事务是刻意的固定岗位节点）→ 保持超管兜底；
- 有效 USER 节点与管理员配置的节点 → 一律不动。

`db` fixture 用例结束统一 rollback —— 临时改动（如把 manager1 置 deleted）不会残留。
"""

import json
import uuid

from sqlalchemy import select

from app.modules.approval.models import ApprovalDefinition, ApprovalNode
from app.modules.auth.models import User
from app.seeds.init_data import _repair_user_nodes, _seed_flow

SUF = uuid.uuid4().hex[:8]


def _mk_def(db, code: str) -> ApprovalDefinition:
    d = ApprovalDefinition(code=code, name=f"fb_{SUF}", biz_type="oa", remark="test")
    db.add(d)
    db.flush()
    return d


def _mk_node(db, d: ApprovalDefinition, seq: int, name: str, **kw) -> ApprovalNode:
    n = ApprovalNode(
        definition_id=d.id,
        seq=seq,
        node_name=name,
        node_type="approval",
        approver_type=kw.get("approver_type", "ROLE"),
        approver_value=kw.get("approver_value", "super"),
        approver_name=kw.get("approver_name", name),
        sign_mode=kw.get("sign_mode", "or"),
    )
    db.add(n)
    db.flush()
    return n


def test_repair_realigns_fallback_labeled_node_to_org(db):
    """历史超管兜底节点（带标记）→ 对齐到组织岗位 + block；再跑一遍幂等。"""
    d = _mk_def(db, f"fb_realign_{SUF}")
    n = _mk_node(
        db, d, 1, "部门负责人审批",
        approver_type="ROLE", approver_value="super",
        approver_name="部门负责人审批（未找到账号，暂由超管审批）",
    )
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "DEPT_LEADER"
    assert n.approver_value == ""
    assert n.approver_name == "部门负责人审批"
    assert json.loads(d.options or "{}").get("approverEmptyAction") == "block"
    # 幂等：标记已去除，再修复不再改动
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "DEPT_LEADER"


def test_repair_dead_user_node_falls_back_to_org(db):
    """USER 节点指向死 id 且声明账号解析不到 → 组织岗位回落（不退超管）。"""
    d = _mk_def(db, f"fb_dead_{SUF}")
    n = _mk_node(
        db, d, 1, "分管领导审批",
        approver_type="USER", approver_value="999999999", approver_name="旧领导",
    )
    u = db.scalar(select(User).where(User.username == "leader1", User.deleted == 0))
    assert u is not None
    u.deleted = 1  # 模拟生产：演示账号不存在（fixture rollback 兜底恢复）
    db.flush()
    _repair_user_nodes(db, d, ((1, "分管领导审批", "leader1"),))
    assert n.approver_type == "PARENT_DEPT_LEADER"
    assert n.approver_name == "分管领导审批"
    assert json.loads(d.options or "{}").get("approverEmptyAction") == "block"


def test_repair_unmapped_user_keeps_super_fallback(db):
    """无映射账号（tech1 刻意固定岗位）→ 仍退超管兜底并带标记。"""
    d = _mk_def(db, f"fb_tech_{SUF}")
    n = _mk_node(
        db, d, 1, "技术负责人审批",
        approver_type="USER", approver_value="999999999", approver_name="技术负责人",
    )
    u = db.scalar(select(User).where(User.username == "tech1", User.deleted == 0))
    assert u is not None
    u.deleted = 1  # 模拟生产：固定岗位账号不存在（fixture rollback 兜底恢复）
    db.flush()
    _repair_user_nodes(db, d, ((1, "技术负责人审批", "tech1"),))
    assert n.approver_type == "ROLE" and n.approver_value == "super"
    assert "暂由超管审批" in n.approver_name
    assert not d.options or json.loads(d.options).get("approverEmptyAction") != "block"


def test_repair_valid_user_node_untouched(db):
    """有效 USER 节点（账号健在）→ 一律不动（保留管理员改动）。"""
    d = _mk_def(db, f"fb_valid_{SUF}")
    u = db.scalar(select(User).where(User.username == "manager1", User.deleted == 0))
    assert u is not None
    n = _mk_node(
        db, d, 1, "部门负责人审批",
        approver_type="USER", approver_value=str(u.id), approver_name=u.name or u.username,
    )
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "USER" and n.approver_value == str(u.id)


def test_seed_flow_missing_node_created_as_org(db):
    """定义存在但节点缺失 → 补建为组织岗位（不留「永远没有审批人」的流程）。"""
    code = f"fb_missing_{SUF}"
    d = _mk_def(db, code)
    _seed_flow(db, code=code, name="x", biz_type="oa", remark="", nodes=((1, "部门负责人审批", "manager1"),))
    db.flush()  # SessionLocal(autoflush=False)：补建的节点要显式 flush 才可见
    n = db.scalar(
        select(ApprovalNode).where(ApprovalNode.definition_id == d.id, ApprovalNode.seq == 1, ApprovalNode.deleted == 0)
    )
    assert n is not None
    assert n.approver_type == "DEPT_LEADER"
    assert json.loads(d.options or "{}").get("approverEmptyAction") == "block"


def test_seed_flow_creation_uses_org_fallback_when_user_missing(db):
    """全新安装且演示账号不存在（生产口径）→ 创建路径直接落组织岗位 + block。"""
    u = db.scalar(select(User).where(User.username == "manager1", User.deleted == 0))
    assert u is not None
    u.deleted = 1
    db.flush()
    code = f"fb_new_{SUF}"
    _seed_flow(db, code=code, name="新流程", biz_type="oa", remark="", nodes=((1, "部门负责人审批", "manager1"),))
    db.flush()  # autoflush=False：显式 flush 后再查
    d = db.scalar(select(ApprovalDefinition).where(ApprovalDefinition.code == code, ApprovalDefinition.deleted == 0))
    assert d is not None
    assert json.loads(d.options or "{}").get("approverEmptyAction") == "block"
    n = db.scalar(
        select(ApprovalNode).where(ApprovalNode.definition_id == d.id, ApprovalNode.seq == 1, ApprovalNode.deleted == 0)
    )
    assert n is not None and n.approver_type == "DEPT_LEADER"


def test_repair_demo_user_node_in_prod_maps_to_org(db, monkeypatch):
    """生产环境（ENV=prod）即使演示账号存在（历史 dev 种子遗留）也不继续绑在它上面。"""
    from app.core.config import settings

    d = _mk_def(db, f"fb_prod_repair_{SUF}")
    u = db.scalar(select(User).where(User.username == "manager1", User.deleted == 0))
    assert u is not None
    n = _mk_node(
        db, d, 1, "部门负责人审批",
        approver_type="USER", approver_value=str(u.id), approver_name=u.name or u.username,
    )
    monkeypatch.setattr(settings, "env", "prod")
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "DEPT_LEADER" and n.approver_value == ""
    assert n.approver_name == "部门负责人审批"
    # 幂等
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "DEPT_LEADER"


def test_repair_admin_changed_node_untouched_in_prod(db, monkeypatch):
    """管理员把种子节点改成别的用户 → 生产 repair 不改动（只转换确实指向演示账号的节点）。"""
    from app.core.config import settings

    d = _mk_def(db, f"fb_prod_admin_{SUF}")
    other = db.scalar(select(User).where(User.username == "leader1", User.deleted == 0))
    assert other is not None
    n = _mk_node(
        db, d, 1, "部门负责人审批",
        approver_type="USER", approver_value=str(other.id), approver_name=other.name or other.username,
    )
    monkeypatch.setattr(settings, "env", "prod")
    _repair_user_nodes(db, d, ((1, "部门负责人审批", "manager1"),))
    assert n.approver_type == "USER" and n.approver_value == str(other.id)


def test_seed_flow_creation_in_prod_uses_org_even_if_demo_user_exists(db, monkeypatch):
    """生产全新种子：演示账号存在也按组织岗位落节点（不落到 manager1/leader1 的个人 id）。"""
    from app.core.config import settings

    code = f"fb_prod_new_{SUF}"
    monkeypatch.setattr(settings, "env", "prod")
    _seed_flow(db, code=code, name="新流程", biz_type="oa", remark="", nodes=((1, "部门负责人审批", "manager1"),))
    db.flush()
    d = db.scalar(select(ApprovalDefinition).where(ApprovalDefinition.code == code, ApprovalDefinition.deleted == 0))
    assert d is not None
    n = db.scalar(
        select(ApprovalNode).where(ApprovalNode.definition_id == d.id, ApprovalNode.seq == 1, ApprovalNode.deleted == 0)
    )
    assert n is not None and n.approver_type == "DEPT_LEADER", n and (n.approver_type, n.approver_value)
