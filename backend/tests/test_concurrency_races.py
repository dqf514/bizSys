"""并发与竞态回归（P1-85）。

全仓此前只有 1 个并发用例（`test_numbering.py::test_next_no_concurrent_unique`）。
本文件补 4 类**零覆盖**的竞态：

1. **或签并发审批** —— 两个审批人同时点「同意」：只能有一人成功，实例只 approved 一次，
   `approval_record` 只有一条 agree，另一条待办被作废。
2. **withdraw 竞态** —— 发起人双击撤回：只能撤回一次，不会产出「实例 withdrawn / 单据 approved」分叉。
3. **`registry.apply_result` 幂等** —— 全 tests/ 此前零引用。两个线程并发回写同一单据：
   状态只写一次、`on_approved` 副作用只执行一次（靠 `with_for_update` + 锁内复查 `approving`）。
4. **审计链并发写** —— 多线程各写若干条审计：链不分叉（`chain_seq` 唯一且连续、
   `prev_hash` 与上一行 `row_hash` 逐条咬合）。

主审已给 `engine` 加实例行锁、`apply_result` 加行锁、`audit` 链头改 NOWAIT 重试 ——
这些用例就是那三处改动的回归网。
"""

import threading
import uuid
from types import SimpleNamespace

from sqlalchemy import func, select, text

from app.common import audit as audit_svc
from app.core.db import SessionLocal
from app.core.exceptions import BizException
from app.modules.approval import engine, registry
from app.modules.approval.models import (
    ApprovalDefinition,
    ApprovalInstance,
    ApprovalNode,
    ApprovalRecord,
    ApprovalTask,
)
from app.modules.auth.models import User
from app.modules.project.models import Project

UUID = uuid.uuid4().hex[:8]


def _user(db, username):
    return db.scalar(select(User).where(User.username == username, User.deleted == 0))


def _biz_id() -> int:
    return uuid.uuid4().int % 10**9 + 10**9


def _mk_or_definition(db, code: str, approver_ids: list[int]) -> ApprovalDefinition:
    """单节点或签流程：任一审批人通过即推进。"""
    d = ApprovalDefinition(
        code=code,
        name=f"并发用例_{UUID}",
        biz_type="contract",
        flow_version=1,
        enabled=1,
    )
    db.add(d)
    db.flush()
    db.add(
        ApprovalNode(
            definition_id=d.id,
            seq=1,
            node_name="或签节点",
            node_type="approval",
            sign_mode="or",
            approver_type="USER",
            approver_value=",".join(str(i) for i in approver_ids),
            approver_name="并发审批人",
        )
    )
    db.commit()
    db.refresh(d)
    return d


def _run(workers):
    """并发跑若干 worker，返回每个 worker 的结果（成功值或异常）。"""
    results: list = [None] * len(workers)
    barrier = threading.Barrier(len(workers))

    def wrap(idx, fn):
        try:
            barrier.wait(timeout=10)
            results[idx] = ("ok", fn())
        except BizException as exc:
            results[idx] = ("biz", exc.code)
        except Exception as exc:  # noqa: BLE001
            results[idx] = ("err", f"{exc.__class__.__name__}: {exc}")

    threads = [threading.Thread(target=wrap, args=(i, fn)) for i, fn in enumerate(workers)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=60)
    return results


# ---------------- 1. 或签并发审批 ----------------


def test_or_sign_concurrent_approve_only_one_wins(client, admin_headers, db):
    admin = _user(db, "admin")
    m1 = _user(db, "manager1")
    l1 = _user(db, "leader1")

    code = f"ut_or_{UUID}"
    _mk_or_definition(db, code, [m1.id, l1.id])
    biz = _biz_id()

    s = SessionLocal()
    try:
        inst = engine.start(
            s,
            biz_type="contract",
            biz_id=biz,
            definition_code=code,
            title="或签并发",
            initiator=admin,
        )
        s.commit()
        inst_id = inst.id
        tasks = list(
            s.scalars(
                select(ApprovalTask).where(
                    ApprovalTask.instance_id == inst_id, ApprovalTask.status == "pending"
                )
            )
        )
        assert len(tasks) == 2, f"或签节点应产生 2 条待办，实际 {len(tasks)}"
        pairs = [(t.id, t.assignee_id) for t in tasks]
    finally:
        s.close()

    def make(task_id, assignee_id):
        def _w():
            sess = SessionLocal()
            try:
                u = sess.get(User, assignee_id)
                out = engine.approve(sess, task_id, u, "并发同意")
                sess.commit()
                return out.status
            finally:
                sess.close()

        return _w

    results = _run([make(tid, aid) for tid, aid in pairs])
    oks = [r for r in results if r[0] == "ok"]
    fails = [r for r in results if r[0] != "ok"]
    assert len(oks) == 1, f"或签并发必须只有一人成功：{results}"
    assert len(fails) == 1, results
    # 失败方必须是业务异常（70005 状态已变 / 70001 无待办 / 70002 非当前审批人），不能是崩溃
    assert fails[0][0] == "biz", f"并发失败方抛了非业务异常：{fails[0]}"
    assert fails[0][1] in (70005, 70001, 70002), fails[0]

    chk = SessionLocal()
    try:
        inst = chk.get(ApprovalInstance, inst_id)
        assert inst.status == "approved"
        agrees = chk.scalar(
            select(func.count())
            .select_from(ApprovalRecord)
            .where(ApprovalRecord.instance_id == inst_id, ApprovalRecord.action == "agree")
        )
        assert agrees == 1, f"并发下写了两条 agree 记录：{agrees}"
        pending = chk.scalar(
            select(func.count())
            .select_from(ApprovalTask)
            .where(ApprovalTask.instance_id == inst_id, ApprovalTask.status == "pending")
        )
        assert pending == 0, "还有待办没被作废"
    finally:
        chk.close()


# ---------------- 2. withdraw 竞态 ----------------


def test_concurrent_withdraw_only_once(client, admin_headers, db):
    admin = _user(db, "admin")
    m1 = _user(db, "manager1")
    code = f"ut_wd_{UUID}"
    _mk_or_definition(db, code, [m1.id])
    biz = _biz_id()

    s = SessionLocal()
    try:
        inst = engine.start(
            s, biz_type="contract", biz_id=biz, definition_code=code, title="撤回竞态", initiator=admin
        )
        s.commit()
        inst_id = inst.id
    finally:
        s.close()

    def _w():
        sess = SessionLocal()
        try:
            u = sess.get(User, admin.id)
            out = engine.withdraw(sess, inst_id, u, "并发撤回")
            sess.commit()
            return out.status
        finally:
            sess.close()

    results = _run([_w, _w])
    oks = [r for r in results if r[0] == "ok"]
    assert len(oks) == 1, f"撤回竞态必须只成功一次：{results}"
    assert oks[0][1] == "withdrawn"

    chk = SessionLocal()
    try:
        inst = chk.get(ApprovalInstance, inst_id)
        assert inst.status == "withdrawn"
        n = chk.scalar(
            select(func.count())
            .select_from(ApprovalRecord)
            .where(ApprovalRecord.instance_id == inst_id, ApprovalRecord.action == "withdraw")
        )
        assert n == 1, f"并发撤回写了两条 withdraw 记录：{n}"
    finally:
        chk.close()


def test_withdraw_after_approve_rejected(client, admin_headers, db):
    """已有审批人处理 → 不能撤回（避免「实例 withdrawn / 单据 approved」状态分叉）。"""
    admin = _user(db, "admin")
    m1 = _user(db, "manager1")
    code = f"ut_wd2_{UUID}"
    _mk_or_definition(db, code, [m1.id])
    biz = _biz_id()

    s = SessionLocal()
    try:
        inst = engine.start(
            s, biz_type="contract", biz_id=biz, definition_code=code, title="先审后撤", initiator=admin
        )
        s.commit()
        inst_id = inst.id
        task = s.scalar(
            select(ApprovalTask).where(ApprovalTask.instance_id == inst_id, ApprovalTask.status == "pending")
        )
        engine.approve(s, task.id, m1, "同意")
        s.commit()
        try:
            engine.withdraw(s, inst_id, admin, "撤回")
            raise AssertionError("已处理过的实例被撤回了")
        except BizException as exc:
            assert exc.code == 70005, exc.code
        s.rollback()
    finally:
        s.close()


# ---------------- 3. apply_result 幂等 ----------------


def test_apply_result_idempotent_sequential(db, monkeypatch):
    """第二次调用必须返回 None（状态已不是 approving），不重复执行副作用。"""
    calls: list[int] = []
    monkeypatch.setattr(registry, "load_callable", lambda _path: (lambda s, row, ev: calls.append(row.id)))

    biz = f"ut_apply_seq_{UUID}"
    binding = registry.FlowBinding(
        biz_type=biz,
        label="并发回写",
        model_path="app.modules.project.models:Project",
        approving_status="approving",
        approved_status="planning",
        on_approved="ut:hook",
        doc_no_field="project_no",
    )
    monkeypatch.setitem(registry._bindings, biz, binding)

    p = Project(project_no=f"PJ{UUID}", name=f"回写_{UUID}", status="approving")
    db.add(p)
    db.commit()
    db.refresh(p)
    pid = p.id

    ev = SimpleNamespace(instance_id=12345, operator_id=1)
    first = registry.apply_result(db, biz, pid, "approved", ev)
    db.commit()
    assert first is not None
    assert first.status == "planning"
    assert len(calls) == 1

    second = registry.apply_result(db, biz, pid, "approved", ev)
    db.commit()
    assert second is None, "第二次回写应当被幂等守卫拦下"
    assert len(calls) == 1, "on_approved 副作用执行了两次"

    db.refresh(p)
    assert p.status == "planning"


def test_apply_result_concurrent_hook_runs_once(db, monkeypatch):
    """两个线程并发回写同一单据：状态只写一次、on_approved 只跑一次。"""
    calls: list[int] = []
    lock = threading.Lock()

    def hook(_s, row, _ev):
        with lock:
            calls.append(row.id)

    monkeypatch.setattr(registry, "load_callable", lambda _path: hook)

    biz = f"ut_apply_conc_{UUID}"
    binding = registry.FlowBinding(
        biz_type=biz,
        label="并发回写",
        model_path="app.modules.project.models:Project",
        approving_status="approving",
        approved_status="planning",
        on_approved="ut:hook",
        doc_no_field="project_no",
    )
    monkeypatch.setitem(registry._bindings, biz, binding)

    p = Project(project_no=f"PJ{UUID}c", name=f"并发回写_{UUID}", status="approving")
    db.add(p)
    db.commit()
    db.refresh(p)
    pid = p.id
    ev = SimpleNamespace(instance_id=999, operator_id=1)

    def _w():
        sess = SessionLocal()
        try:
            out = registry.apply_result(sess, biz, pid, "approved", ev)
            sess.commit()
            return "applied" if out is not None else "skipped"
        finally:
            sess.close()

    results = _run([_w, _w])
    oks = [r for r in results if r[0] == "ok"]
    assert len(oks) == 2, results
    applied = [r[1] for r in oks if r[1] == "applied"]
    skipped = [r[1] for r in oks if r[1] == "skipped"]
    assert len(applied) == 1, f"并发回写必须只生效一次：{results}"
    assert len(skipped) == 1
    assert len(calls) == 1, f"on_approved 副作用执行了 {len(calls)} 次"

    chk = SessionLocal()
    try:
        row = chk.get(Project, pid)
        assert row.status == "planning"
    finally:
        chk.close()


def test_apply_result_ignores_unmanaged_and_missing(db):
    """未托管（managed=False）的 biz_type 与不存在的单据都返回 None，不抛错。"""
    assert registry.apply_result(db, "contract", 1, "approved", SimpleNamespace(instance_id=1)) is None
    assert registry.apply_result(db, f"nope_{UUID}", 1, "approved", SimpleNamespace(instance_id=1)) is None


# ---------------- 4. 审计链并发写 ----------------


def test_audit_chain_concurrent_no_fork(client, admin_headers):
    """多线程并发写审计：链不分叉 —— chain_seq 唯一且连续，prev_hash 逐条咬合。"""
    marker = f"ut_chain_{UUID}"
    threads_n = 4
    per_thread = 5

    def _w():
        sess = SessionLocal()
        try:
            for i in range(per_thread):
                audit_svc.record(
                    sess,
                    user_id=1,
                    module="ut",
                    action=f"{marker}_{i}",
                    detail={"i": i},
                )
                sess.commit()
        finally:
            sess.close()

    results = _run([_w] * threads_n)
    assert all(r[0] == "ok" for r in results), results

    chk = SessionLocal()
    try:
        # 全局：chain_seq 不允许重复（重复 = 分叉）
        dup = chk.execute(
            text(
                "SELECT chain_seq, COUNT(*) c FROM sys_audit_log "
                "WHERE chain_seq IS NOT NULL GROUP BY chain_seq HAVING c > 1"
            )
        ).all()
        assert not dup, f"审计链分叉（chain_seq 重复）：{dup}"

        mine = chk.execute(
            text("SELECT MIN(chain_seq), COUNT(*) FROM sys_audit_log WHERE action LIKE :m"),
            {"m": f"{marker}%"},
        ).one()
        min_seq, mine_count = int(mine[0] or 0), int(mine[1] or 0)
        # 尽力而为档（audit.py）允许锁竞态失败：行进 sys_audit_failure 台账，不静默丢。
        # 断言缺口在台账里对得上 —— 链完整性（不分叉/咬合）由下面两段验证。
        expected_n = threads_n * per_thread
        assert mine_count <= expected_n
        if mine_count < expected_n:
            noted = chk.execute(
                text("SELECT COUNT(*) FROM sys_audit_failure WHERE action LIKE :m"),
                {"m": f"{marker}%"},
            ).scalar()
            assert noted >= expected_n - mine_count, (
                f"并发写丢了审计行且台账无记录：落库 {mine_count}/{expected_n}，台账 {noted}"
            )

        # 从我第一条往后的窗口内，prev_hash 必须逐条咬合上一行的 row_hash
        links = chk.execute(
            text(
                "SELECT chain_seq, prev_hash, row_hash FROM sys_audit_log "
                "WHERE chain_seq IS NOT NULL AND chain_seq >= :s ORDER BY chain_seq"
            ),
            {"s": min_seq},
        ).all()
        seqs = [int(r[0]) for r in links]
        assert seqs == list(range(seqs[0], seqs[0] + len(seqs))), "chain_seq 不连续（并发写出了空洞）"
        for prev, cur in zip(links, links[1:], strict=False):
            assert cur[1] == prev[2], (
                f"链断裂：seq={cur[0]} 的 prev_hash != seq={prev[0]} 的 row_hash"
            )
    finally:
        chk.close()
