"""一键清空测试数据（破坏性，字母序最后执行）：清空集/保留集断言 + 会话失效 + 清空后重种子。

**本文件必须整体包在 try/finally 里。**
清空会删掉非 admin 用户、重置 `sys_number_seq`，随后必须重跑种子并把
`approval_node.approver_value` 手工重指向新用户 id。任一断言失败如果直接抛出，
重种子与重指向都不执行 → 保留集里的审批节点**永久**指向已删用户 id，
下一轮 conftest 的幂等种子修不回来，后续全部审批用例连环失败。
"""

import uuid

from conftest import post_login
from sqlalchemy import func, select

from app.core.db import SessionLocal
from app.modules.admin.models import AuditLog, Dept, DictType, LoginLog, Menu, Role
from app.modules.approval.models import ApprovalDefinition, ApprovalInstance, ApprovalNode, ApprovalRecord
from app.modules.auth.models import User
from app.modules.contract.models import Contract
from app.modules.crm.models import Customer
from app.modules.ehs.models import DestroyRecord
from app.modules.hr.models import HrAuthorizationEvent
from app.modules.knowledge.models import LinkLog as KnowledgeLinkLog
from app.modules.maintenance.service import RETAINED_AUDIT_TABLES
from app.modules.modelcenter.models import ScanLog
from app.modules.quality.models import ControlledDoc
from app.modules.recycle.models import RecycleBin
from app.modules.visitor.models import VisitorAccessLog, VisitorNda

UUID = uuid.uuid4().hex[:8]

#: 合规证据表必须**恰好**是这 12 张 —— 少一张就等于给「一个 admin 账号 + 密码 + CLEAR
#: 销毁证据」开了口子（这正是审计评审的高频不符合项）。
EXPECTED_RETAINED = {
    "sys_audit_log",  # 审计追踪 + 哈希链
    "kb_link_log",  # 外部分享访问/上传留痕（只追加）
    "vis_access_log",  # 访客通行审计（只追加）
    "vis_nda",  # 保密协议电子签证据
    "hr_authorization_event",  # 授权变更轨迹（只追加，B9-C3）
    "sys_login_log",  # 登录/失败/MFA 事件
    "approval_instance",  # 审批实例（含表单快照）
    "approval_record",  # 审批时间线（谁在何时同意了什么）
    "sys_recycle_bin",  # 保留期内的回收站条目（清空会绕过 180 天闸门）
    "qms_controlled_doc",  # 受控文件登记册（0.37.0；体系文件是审厂证据，不发号故不清空）
    "ehs_destroy_record",  # 数据与样件销毁单（0.38.0；不可逆动作的留痕，发 DS 单号但不清空）
    "mc_scan_log",  # 模型中心每日扫描发现留痕（0.39.0；只追加、无改删端点、不发号）
    "sys_api_key_call_log",  # API Key 调用历史（0.54.0；只追加的接口调用证据）
    "crm_supplier_list_snapshot",  # 合格供应商名录签名快照（0.107.0；防篡改版本证据，版本单调递增）
    "prj_shipment_event",  # 发运在途与异常只追加轨迹（0.109.0；异常闭环也走追加不改原记录）
}


def _count(model) -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(func.count()).select_from(model)) or 0
    finally:
        db.close()


def _reseed_and_repoint() -> None:
    """重跑种子补回演示账号，并把种子流程 USER 节点的 approver_value 重指到新 id。

    purge 删除用户后种子以新 id 重建，节点里存的旧 id 会变成悬空引用。
    （会签节点为 CSV：approver_name / approver_value 同位映射）
    """
    from app.seeds import init_data

    init_data.main()
    db = SessionLocal()
    try:
        name_to_username = {
            "部门负责人": "manager1",
            "分管领导": "leader1",
            "系统管理员": "admin",
            "技术负责人": "tech1",
            "质量负责人": "qa1",
        }
        for n in db.scalars(select(ApprovalNode).where(ApprovalNode.approver_type == "USER")):
            names = [s.strip() for s in (n.approver_name or "").split(",") if s.strip()]
            values = [s.strip() for s in (n.approver_value or "").split(",") if s.strip()]
            if not names or len(names) != len(values):
                continue
            new_values = []
            for uname in names:
                username = name_to_username.get(uname)
                uid = (
                    db.scalar(select(User.id).where(User.username == username, User.deleted == 0))
                    if username
                    else None
                )
                if not uid:
                    break
                new_values.append(str(uid))
            else:
                n.approver_value = ",".join(new_values)
        db.commit()
    finally:
        db.close()


def _restore_backup_dir(client) -> None:
    """把备份目录配置改回空（否则后续用例的备份会写到 tmp_path）。"""
    try:
        r = post_login(client, "admin", "Admin@123456").json()
        token = r.get("data", {}).get("access_token")
        if not token:
            return
        client.put(
            "/api/v1/admin/maintenance/settings",
            headers={"Authorization": f"Bearer {token}"},
            json={"backup": {"dir": ""}},
        )
    except Exception:  # noqa: BLE001 收尾失败不应掩盖原始断言失败
        pass


def _admin_id() -> int:
    db = SessionLocal()
    try:
        return db.scalar(select(User.id).where(User.username == "admin", User.deleted == 0))
    finally:
        db.close()


def _prepare_purge_code(client, admin_headers) -> str:
    """B14：清空前必须拿到管理员邮箱确认码（第三道闸门）。直接从 Redis 读，不依赖真实发信。"""
    from app.core.redis import get_redis

    db = SessionLocal()
    try:
        admin = db.scalar(select(User).where(User.username == "admin", User.deleted == 0))
        if not (admin.email or "").strip():
            admin.email = f"admin-{UUID}@purge.local"
            db.commit()
    finally:
        db.close()

    r = get_redis()
    for key in list(r.scan_iter("purge_code*")):
        r.delete(key)

    resp = client.post("/api/v1/admin/maintenance/purge/send-code", headers=admin_headers).json()
    assert resp["code"] == 0, resp
    code = r.get(f"purge_code:{_admin_id()}")
    assert code, "确认码没写进 Redis"
    return code


def test_purge_clears_test_data(client, admin_headers, tmp_path, monkeypatch):
    # 全量套件可能超过 15 分钟（access token 有效期），而 admin_headers 是 session 级
    # （套件开始登录一次）——按字母序最后执行的本用例必然持过期 token（20001 登录已过期）。
    # 重新登录取新鲜 token（顺带让「清空后会话失效」的断言更有意义：新会话也被吊销）。
    fresh = post_login(client, "admin", "Admin@123456").json()
    assert fresh["code"] == 0, fresh
    admin_headers = {"Authorization": f"Bearer {fresh['data']['access_token']}"}

    # 备份产物落临时目录，避免污染开发库的 backups。
    # `backup_dir()` 强制「备份目录必须位于 BACKUP_ROOT_DIR 之下」（路径穿越防护），
    # 所以不能把 `backup.dir` 直接设成 tmp_path —— 要改的是**根目录**。
    from app.core.config import settings

    monkeypatch.setattr(settings, "backup_root_dir", str(tmp_path))
    r = client.put(
        "/api/v1/admin/maintenance/settings",
        headers=admin_headers,
        json={"backup": {"dir": ""}},
    ).json()
    assert r["code"] == 0

    email_code = _prepare_purge_code(client, admin_headers)

    try:
        # 造业务数据
        r = client.post(
            "/api/v1/crm/customers",
            headers=admin_headers,
            json={"name": f"清空测试客户_{UUID}", "level": "A"},
        ).json()
        assert r["code"] == 0, r
        cust_id = r["data"]["id"]
        r = client.post(
            "/api/v1/contract/contracts",
            headers=admin_headers,
            json={"name": f"清空测试合同_{UUID}", "customer_id": cust_id, "amount": 1},
        ).json()
        assert r["code"] == 0, r

        assert _count(Customer) > 0 and _count(Contract) > 0
        menus_before = _count(Menu)
        dicts_before = _count(DictType)
        flows_before = _count(ApprovalDefinition)
        roles_before = _count(Role)
        audit_before = _count(AuditLog)
        # 合规证据表的清空前基线（清空后必须一行不少）
        retained_before = {
            "sys_audit_log": audit_before,
            "kb_link_log": _count(KnowledgeLinkLog),
            "vis_access_log": _count(VisitorAccessLog),
            "vis_nda": _count(VisitorNda),
            "hr_authorization_event": _count(HrAuthorizationEvent),
            "sys_login_log": _count(LoginLog),
            "approval_instance": _count(ApprovalInstance),
            "approval_record": _count(ApprovalRecord),
            "sys_recycle_bin": _count(RecycleBin),
            "qms_controlled_doc": _count(ControlledDoc),
            "ehs_destroy_record": _count(DestroyRecord),
            "mc_scan_log": _count(ScanLog),
        }

        # 执行清空（B14：密码 + 确认词 + 邮箱确认码）
        r = client.post(
            "/api/v1/admin/maintenance/purge",
            headers=admin_headers,
            json={"password": "Admin@123456", "confirm": "CLEAR", "emailCode": email_code},
        ).json()
        assert r["code"] == 0, r
        counts = r["data"]["counts"]
        assert counts.get("sys_user", 0) >= 1  # 删掉了非 admin 用户
        assert r["data"]["backup"]["name"].endswith(".sql.gz")  # 清空前自动备份

        # 0.16.0 起备份 meta 必须带 sha256（否则恢复前无法校验完整性）
        backup_meta = r["data"]["backup"]
        assert backup_meta.get("sha256"), f"备份 meta 缺 sha256：{backup_meta}"

        # ---- 合规证据表：必须是且仅是这 12 张，且一行不少 ----
        assert set(r["data"]["retainedAuditTables"]) == EXPECTED_RETAINED, (
            "合规证据保留集变了 —— 少一张就是「admin + 密码 + CLEAR 能销毁证据」的口子，"
            f"多一张说明清空范围被意外收窄。实际：{sorted(r['data']['retainedAuditTables'])}"
        )
        # 服务端常量与接口出参必须一致（防止有人只改一边）
        assert {m.__tablename__ for m in RETAINED_AUDIT_TABLES} == EXPECTED_RETAINED

        db = SessionLocal()
        try:
            # 保留集
            assert _count(Menu) == menus_before
            assert _count(DictType) == dicts_before
            assert _count(ApprovalDefinition) == flows_before
            assert _count(Role) == roles_before
            assert _count(Dept) > 0
            usernames = list(db.scalars(select(User.username)))
            assert usernames == ["admin"]
            # 清空集
            assert _count(Customer) == 0 and _count(Contract) == 0
            # 审计日志**保留**：清空前已有记录 + 本次清空记录
            actions = list(db.scalars(select(AuditLog.action)))
            assert "maintenance_purge" in actions
            assert len(actions) >= audit_before
        finally:
            db.close()

        # 合规证据表逐张校验行数不减少（审批实例/时间线被移出清空集后尤其重要）
        for table, before in retained_before.items():
            after = {
                "sys_audit_log": _count(AuditLog),
                "kb_link_log": _count(KnowledgeLinkLog),
                "vis_access_log": _count(VisitorAccessLog),
                "vis_nda": _count(VisitorNda),
                "hr_authorization_event": _count(HrAuthorizationEvent),
                "sys_login_log": _count(LoginLog),
                "approval_instance": _count(ApprovalInstance),
                "approval_record": _count(ApprovalRecord),
                "sys_recycle_bin": _count(RecycleBin),
                "qms_controlled_doc": _count(ControlledDoc),
                "ehs_destroy_record": _count(DestroyRecord),
                "mc_scan_log": _count(ScanLog),
            }[table]
            assert after >= before, f"合规证据表 {table} 被清空了：{before} → {after}"

        # manager1 已被删除：登录失败；admin 正常
        r = post_login(client, "manager1", "Test@123456").json()
        assert r["code"] != 0
        r = post_login(client, "admin", "Admin@123456").json()
        assert r["code"] == 0
    finally:
        # 无论断言在哪一步失败，都必须把库恢复到「后续用例可用」的状态，
        # 否则审批节点会永久指向已删用户 id，下一轮全量测试连环失败。
        _reseed_and_repoint()
        _restore_backup_dir(client)

    # 收尾自检：重种子后演示账号必须回来了（放在 finally 之外，让失败可见）
    db = SessionLocal()
    try:
        assert db.scalar(select(User).where(User.username == "manager1", User.deleted == 0)), (
            "重种子后 manager1 不存在 —— 后续审批用例会全部失败"
        )
        assert db.scalar(select(User).where(User.username == "leader1", User.deleted == 0))
    finally:
        db.close()
