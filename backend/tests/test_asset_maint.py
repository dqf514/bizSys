"""资产运维台账的 HTTP 口径（模型中心 0.37.0）。

覆盖：

- 保养工单：`MT` 取号、`complete` 必填完成日期、**日期守卫的字符串 / `date` 归一回归**
  （请求里是字符串、库里是 `date`，归一前会 500）、`delay` 必填延迟原因、完工后锁定；
- 旧计量校准（0.48.0 起只读归档）：写端点下线、读取仍**有效期读时算**（`statusHint`）；
- 软件许可：编号手填唯一、**有效期读时算**（`statusHint`）、作废即锁定；
- 工装夹具：`lifeRate` / `lifeHint` 读时算、**超额定不得验证投用**、被刀路引用禁删；
- 铸铁平台 / 转台作业：停用平台不可被新作业引用（引用校验）、已建作业开工被守卫拦、
  被作业引用的平台禁删；
- `/counts` `/meta` 静态路径不被 `/{rid}` 吃掉。

**隔离**：所有设备号 / 器具号都用 `SUF` 派生 —— `mes/guards.py::calibration_valid` 按
`ast_calibration.asset_no = 工单 machine_id` 拦截开工，用 `M01` 这类共用机台号会污染
`test_digitalasset` / `test_linkage_idempotent` / `test_mes`。
"""

from __future__ import annotations

import contextlib
import uuid
from collections.abc import Iterator
from datetime import date, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import response as R
from app.core.db import SessionLocal
from app.modules.asset.equipment_models import Equipment
from app.modules.asset.maint_models import Calibration
from app.modules.asset.models import Item
from app.modules.digitalasset.models import CamToolpath

SUF = uuid.uuid4().hex[:8]
BASE = "/api/v1/asset"
TODAY = date.today()
D = lambda offset: (TODAY + timedelta(days=offset)).strftime("%Y-%m-%d")  # noqa: E731


# ---------------- helpers ----------------


@contextlib.contextmanager
def _session(commit: bool = False) -> Iterator[Session]:
    s = SessionLocal()
    try:
        yield s
        if commit:
            s.commit()
    finally:
        s.close()


@pytest.fixture(scope="module")
def ctx(client, admin_headers):
    """真实项目 + 料号 + 设备（`project_no` / `part_no` / `equipment_no` 都是硬引用）。"""
    r = client.post(
        "/api/v1/project/projects",
        headers=admin_headers,
        json={"name": f"资产运维用例项目_{SUF}", "startDate": "2026-01-01", "endDate": "2026-03-31"},
    ).json()
    assert r["code"] == 0, r
    project = r["data"]

    part_no = f"MP{SUF}"
    equipment_no = f"EQ{SUF}"
    with _session(commit=True) as db:
        db.add(Item(code=part_no, name=f"资产运维用例料号_{SUF}"))
        db.add(Equipment(equipment_no=equipment_no, name=f"资产运维用例设备_{SUF}"))
        db.flush()

    return {"projectNo": project["projectNo"], "partNo": part_no, "equipmentNo": equipment_no}


def _transition(client, headers, path: str, rid: int, action: str, values: dict | None = None) -> dict:
    return client.post(
        f"{BASE}{path}/{rid}/transition",
        headers=headers,
        json={"action": action, "values": values or {}},
    ).json()


def _mk_maint_order(client, headers, ctx, **extra) -> dict:
    body = {
        "equipmentNo": ctx["equipmentNo"],
        "orderType": "maintain",
        "planDate": D(7),
        "content": "主轴润滑与导轨清洁",
        "maintainer": "admin",
    }
    body.update(extra)
    r = client.post(f"{BASE}/maint-orders", headers=headers, json=body).json()
    assert r["code"] == 0, r
    return r["data"]


# ---------------- 保养工单 ----------------


def test_maint_order_numbering_and_validation(client, admin_headers, ctx):
    row = _mk_maint_order(client, admin_headers, ctx)
    assert row["orderNo"].startswith("MT"), row
    assert row["status"] == "pending" and row["statusText"] == "待开始"

    # 设备硬引用
    r = client.post(
        f"{BASE}/maint-orders",
        headers=admin_headers,
        json={"equipmentNo": f"NOPE{SUF}", "orderType": "maintain"},
    ).json()
    assert r["code"] == R.ASSET_MAINT_REF_INVALID, r

    # 未知字段 / 枚举非法 / 类型非法
    r = client.post(f"{BASE}/maint-orders", headers=admin_headers, json={"nope": 1}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(f"{BASE}/maint-orders", headers=admin_headers, json={"orderType": "x"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(f"{BASE}/maint-orders", headers=admin_headers, json={"cost": "abc"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(f"{BASE}/maint-orders", headers=admin_headers, json={"planDate": "2026/01/01"}).json()
    assert r["code"] == R.GENERIC_PARAM, r

    # 0.60.0：单号一律自动发放 —— 客户端传的 orderNo 被忽略，另发新号
    r = client.post(
        f"{BASE}/maint-orders",
        headers=admin_headers,
        json={
            "orderNo": row["orderNo"],
            "equipmentNo": ctx["equipmentNo"],
            "orderType": "maintain",
            "content": "传号校验",
        },
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["orderNo"] != row["orderNo"], "客户端注入的编号不应生效"

    # 必填缺失一次性汇总（FB202612160002：空表单曾可直接生成全空工单）
    r = client.post(f"{BASE}/maint-orders", headers=admin_headers, json={"remark": "空表单"}).json()
    assert r["code"] == R.GENERIC_PARAM and "请填写" in (r["message"] or ""), r
    # 费用负数拦截（-200 曾污染资源与成本看板）
    r = client.post(
        f"{BASE}/maint-orders",
        headers=admin_headers,
        json={"equipmentNo": ctx["equipmentNo"], "orderType": "maintain", "content": "x", "cost": -200},
    ).json()
    assert r["code"] == R.GENERIC_PARAM and "不能小于" in (r["message"] or ""), r
    # 开始日期晚于完成日期拦截（此前只有 complete 边守卫，创建畅通无阻）
    r = client.post(
        f"{BASE}/maint-orders",
        headers=admin_headers,
        json={
            "equipmentNo": ctx["equipmentNo"],
            "orderType": "maintain",
            "content": "x",
            "startDate": D(7),
            "endDate": D(3),
        },
    ).json()
    assert r["code"] == R.GENERIC_PARAM and "开始日期" in (r["message"] or ""), r


def test_maint_order_syncs_equipment_status(client, admin_headers, ctx):
    """FB202612160002：开始保养 → 设备置 maintenance；完成 → 回 idle（状态镜像联动）。

    此前零联动：保养开始了设备台账还显示「运行中」，完成后也不恢复。
    """
    row = _mk_maint_order(client, admin_headers, ctx, startDate=D(0))
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r
    with _session() as db:
        eq = db.scalar(select(Equipment).where(Equipment.equipment_no == ctx["equipmentNo"]))
        assert eq is not None and eq.status == "maintenance", eq and eq.status

    r = _transition(client, admin_headers, "/maint-orders", row["id"], "complete", {"end_date": D(0)})
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    with _session() as db:
        eq = db.scalar(select(Equipment).where(Equipment.equipment_no == ctx["equipmentNo"]))
        assert eq is not None and eq.status == "idle", eq and eq.status


def test_maint_order_complete_guard_handles_string_and_date(client, admin_headers, ctx):
    """完成日期不得早于开始日期 —— **两侧类型不一致时不得 500**。

    `apply_transition` 在 guard 之前既不做类型转换、也不回写 `need` 字段：请求里的
    `end_date` 是字符串，库里的 `start_date` 是 `date`，直接比较会抛 TypeError。
    """
    row = _mk_maint_order(client, admin_headers, ctx, startDate=D(0))
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 完成日期必填
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "complete")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r

    # 字符串（请求） < date（库里）→ 97015，而不是 500
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "complete", {"end_date": D(-1)})
    assert r["code"] == R.ASSET_MAINT_GUARD_BLOCKED, r
    # camelCase 别名同样走这条守卫
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "complete", {"endDate": D(-1)})
    assert r["code"] == R.ASSET_MAINT_GUARD_BLOCKED, r
    assert client.get(f"{BASE}/maint-orders/{row['id']}", headers=admin_headers).json()["data"]["status"] == (
        "in_progress"
    )

    # 相等 / 更晚都放行
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "complete", {"end_date": D(0)})
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    assert r["data"]["endDate"] == D(0)

    # 完工 = 证据：不能改、不能删
    r = client.put(f"{BASE}/maint-orders/{row['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r
    r = client.delete(f"{BASE}/maint-orders/{row['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    # 动作码不存在 / 当前状态没有这条边
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "nope")
    assert r["code"] == R.MC_TRANSITION_ACTION_UNKNOWN, r
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "start")
    assert r["code"] == R.MC_TRANSITION_NOT_ALLOWED, r


def test_maint_order_complete_guard_allows_missing_start_date(client, admin_headers, ctx):
    """守卫只管「两侧都填了且顺序不对」，缺开始日期一律放行。"""
    no_start = _mk_maint_order(client, admin_headers, ctx)
    r = _transition(client, admin_headers, "/maint-orders", no_start["id"], "start")
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/maint-orders", no_start["id"], "complete", {"end_date": D(-30)})
    assert r["code"] == 0 and r["data"]["status"] == "done", r


def test_as_date_normalizes_every_shape_the_guard_can_see():
    """`_as_date` 是守卫唯一的类型归一处 —— 解析不了按「没填」放行（由写入环节暴露）。"""
    from app.modules.asset.guards import _as_date

    assert _as_date(None) is None
    assert _as_date("") is None
    assert _as_date("not-a-date") is None
    assert _as_date("2026/01/01") is None
    assert _as_date(" 2026-01-02 ") == date(2026, 1, 2)
    assert _as_date(date(2026, 1, 3)) == date(2026, 1, 3)
    from datetime import datetime

    assert _as_date(datetime(2026, 1, 4, 13, 30)) == date(2026, 1, 4)


def test_maint_order_delay_and_resume(client, admin_headers, ctx):
    row = _mk_maint_order(client, admin_headers, ctx)
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "delay")
    assert r["code"] == R.MC_TRANSITION_NEED_FIELDS, r
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "delay", {"delayReason": "备件未到"})
    assert r["code"] == 0 and r["data"]["status"] == "delayed", r
    assert r["data"]["delayReason"] == "备件未到"

    r = _transition(client, admin_headers, "/maint-orders", row["id"], "resume")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 进行中也能转延迟（两条边同动作码，按源状态区分）
    r = _transition(client, admin_headers, "/maint-orders", row["id"], "delay", {"delay_reason": "停电"})
    assert r["code"] == 0 and r["data"]["status"] == "delayed", r


# ---------------- 计量校准 ----------------


def test_legacy_calibration_archive_is_read_only(client, admin_headers, ctx):
    """旧校准台账（0.48.0 起**只读归档**）：写端点全部下线，读取仍按读时算 `statusHint`。"""
    specs = {
        "OK": (TODAY + timedelta(days=90), "valid"),
        "SOON": (TODAY + timedelta(days=30), "due_soon"),
        "OVER": (TODAY - timedelta(days=1), "overdue"),
        "BLANK": (None, "valid"),  # 没填有效期 → 不预警
    }
    ids: dict[str, int] = {}
    with _session(commit=True) as s:
        for suffix, (until, _hint) in specs.items():
            row = Calibration(
                calib_no=f"CAL-{SUF}-{suffix}",
                asset_no=ctx["equipmentNo"],
                agency="省计量院",
                valid_until=until,
                status="active",
            )
            s.add(row)
            s.flush()
            ids[suffix] = row.id

    r = client.get(f"{BASE}/calibrations", headers=admin_headers, params={"q": f"CAL-{SUF}"}).json()
    assert r["code"] == 0, r
    hints = {i["calibNo"]: i["statusHint"] for i in r["data"]["items"]}
    for suffix, (_until, hint) in specs.items():
        assert hints[f"CAL-{SUF}-{suffix}"] == hint, (suffix, hints)
    assert all(i["archived"] for i in r["data"]["items"])
    assert all(i["statusText"] == "在用" for i in r["data"]["items"])

    r = client.get(f"{BASE}/calibrations/{ids['OVER']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["statusHint"] == "overdue"

    r = client.get(f"{BASE}/calibrations/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["all"] >= len(specs)

    # 写端点一律下线（GET 还在 → 405；没有该路径 → 404）
    assert client.post(f"{BASE}/calibrations", headers=admin_headers, json={"calibNo": f"X-{SUF}"}).status_code == 405
    assert client.put(f"{BASE}/calibrations/{ids['OK']}", headers=admin_headers, json={}).status_code == 405
    assert client.delete(f"{BASE}/calibrations/{ids['OK']}", headers=admin_headers).status_code == 405
    assert (
        client.post(
            f"{BASE}/calibrations/{ids['OK']}/transition", headers=admin_headers, json={"action": "void"}
        ).status_code
        == 404
    )
    # `/meta` 没有了：落到 `/calibrations/{rid}` 上，rid="meta" 解析不了 → 422
    assert client.get(f"{BASE}/calibrations/meta", headers=admin_headers).status_code == 422


# ---------------- 软件许可 ----------------


def test_software_license_status_hint(client, admin_headers, ctx):
    def mk(suffix: str, **extra) -> dict:
        body = {"licenseNo": f"LIC-{SUF}-{suffix}", "softwareName": "CATIA V5", "vendor": "Dassault"}
        body.update(extra)
        r = client.post(f"{BASE}/software-licenses", headers=admin_headers, json=body).json()
        assert r["code"] == 0, r
        return r["data"]

    perpetual = mk("PERP", licenseType="perpetual")
    assert perpetual["seats"] == 1  # 默认 1 席
    assert perpetual["statusHint"] == "active"

    assert mk("SUB", licenseType="subscription", expireDate=D(10))["statusHint"] == "renew_due"
    assert mk("EXP", licenseType="subscription", expireDate=D(-1))["statusHint"] == "expired"

    # 必填两项 / 许可号唯一
    r = client.post(f"{BASE}/software-licenses", headers=admin_headers, json={"softwareName": "x"}).json()
    assert r["code"] == R.GENERIC_PARAM, r
    r = client.post(
        f"{BASE}/software-licenses", headers=admin_headers, json={"licenseNo": perpetual["licenseNo"]}
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r  # 缺 softwareName 先被必填拦下
    r = client.post(
        f"{BASE}/software-licenses",
        headers=admin_headers,
        json={"licenseNo": perpetual["licenseNo"], "softwareName": "重复许可号"},
    ).json()
    assert r["code"] == R.ASSET_MAINT_DUPLICATE, r

    # 绑定设备是硬引用
    r = client.post(
        f"{BASE}/software-licenses",
        headers=admin_headers,
        json={"licenseNo": f"LIC-{SUF}-EQ", "softwareName": "x", "equipmentNo": f"NOPE{SUF}"},
    ).json()
    assert r["code"] == R.ASSET_MAINT_REF_INVALID, r


# ---------------- 工装夹具 ----------------


def test_fixture_life_rate_and_over_limit_guard(client, admin_headers, ctx):
    def mk(suffix: str, **extra) -> dict:
        body = {"fixtureNo": f"FX-{SUF}-{suffix}", "fixtureName": "前保险杠检具", "partNo": ctx["partNo"]}
        body.update(extra)
        r = client.post(f"{BASE}/fixtures", headers=admin_headers, json=body).json()
        assert r["code"] == 0, r
        return r["data"]

    unlimited = mk("FREE")
    assert unlimited["lifeUses"] == 0 and unlimited["usedCount"] == 0
    assert unlimited["lifeRate"] is None and unlimited["lifeHint"] == "ok"

    ok = mk("OK", lifeUses=100, usedCount=20)
    assert ok["lifeRate"] == 20.0 and ok["lifeHint"] == "ok"

    near = mk("NEAR", lifeUses=100, usedCount=90)
    assert near["lifeRate"] == 90.0 and near["lifeHint"] == "near_limit"

    over = mk("OVER", lifeUses=100, usedCount=120)
    assert over["lifeRate"] == 120.0 and over["lifeHint"] == "over_limit"

    # 编号唯一
    r = client.post(f"{BASE}/fixtures", headers=admin_headers, json={"fixtureNo": ok["fixtureNo"]}).json()
    assert r["code"] == R.ASSET_MAINT_DUPLICATE, r

    # 超额定：送修后不得验证投用，只能报废
    r = _transition(client, admin_headers, "/fixtures", over["id"], "maintain")
    assert r["code"] == 0 and r["data"]["status"] == "maintenance", r
    r = _transition(client, admin_headers, "/fixtures", over["id"], "verify")
    assert r["code"] == R.ASSET_MAINT_GUARD_BLOCKED, r
    assert client.get(f"{BASE}/fixtures/{over['id']}", headers=admin_headers).json()["data"]["status"] == "maintenance"
    r = _transition(client, admin_headers, "/fixtures", over["id"], "scrap")
    assert r["code"] == 0 and r["data"]["status"] == "scrapped", r
    r = client.put(f"{BASE}/fixtures/{over['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    # 未超额定：验证放行
    r = _transition(client, admin_headers, "/fixtures", near["id"], "maintain")
    assert r["code"] == 0, r
    r = _transition(client, admin_headers, "/fixtures", near["id"], "verify")
    assert r["code"] == 0 and r["data"]["status"] == "in_use", r

    # 用量改了，寿命提示跟着变（读时算）
    r = client.put(f"{BASE}/fixtures/{ok['id']}", headers=admin_headers, json={"usedCount": 95}).json()
    assert r["code"] == 0 and r["data"]["lifeHint"] == "near_limit", r


def test_fixture_referenced_by_toolpath_cannot_be_deleted(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/fixtures",
        headers=admin_headers,
        json={"fixtureNo": f"FX-{SUF}-REF", "fixtureName": "被刀路引用的工装"},
    ).json()
    assert r["code"] == 0, r
    fixture = r["data"]

    with _session(commit=True) as db:
        db.add(
            CamToolpath(
                toolpath_no=f"TP{SUF}",
                asset_id=f"AF{SUF}",
                asset_revision="A",
                fixture_id=fixture["fixtureNo"],
                machine_id=f"MQ{SUF}",
            )
        )
        db.flush()

    r = client.delete(f"{BASE}/fixtures/{fixture['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    with _session(commit=True) as db:
        tp = db.query(CamToolpath).filter(CamToolpath.toolpath_no == f"TP{SUF}").one()
        tp.deleted = 1
        db.flush()

    r = client.delete(f"{BASE}/fixtures/{fixture['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"{BASE}/fixtures/{fixture['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_NOT_FOUND, r


# ---------------- 铸铁平台 / 转台作业 ----------------


def test_plate_log_lifecycle_and_turntable_job_guards(client, admin_headers, ctx):
    r = client.post(
        f"{BASE}/plate-logs",
        headers=admin_headers,
        json={"plateNo": f"PL-{SUF}", "plateName": "T800 铸铁平台", "workshop": "模型车间"},
    ).json()
    assert r["code"] == 0, r
    plate = r["data"]
    assert plate["status"] == "in_use" and plate["statusText"] == "在用"

    job = client.post(
        f"{BASE}/turntable-jobs",
        headers=admin_headers,
        json={
            "projectNo": ctx["projectNo"],
            "partNo": ctx["partNo"],
            "plateNo": plate["plateNo"],
            "operator": "admin",
            "angle": 90,
        },
    ).json()
    assert job["code"] == 0, job
    job = job["data"]
    assert job["jobNo"].startswith("TT") and job["status"] == "pending"

    # 被转台作业引用的平台禁删
    r = client.delete(f"{BASE}/plate-logs/{plate['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    # 检定合格 → 仍可开工
    r = _transition(client, admin_headers, "/plate-logs", plate["id"], "verify")
    assert r["code"] == 0 and r["data"]["status"] == "verified", r
    r = _transition(client, admin_headers, "/turntable-jobs", job["id"], "start")
    assert r["code"] == 0 and r["data"]["status"] == "in_progress", r

    # 平台停用：已建作业不得开工（守卫），新作业不可引用（引用校验）
    r = _transition(client, admin_headers, "/plate-logs", plate["id"], "disable")
    assert r["code"] == 0 and r["data"]["status"] == "disabled", r
    r = client.post(
        f"{BASE}/turntable-jobs",
        headers=admin_headers,
        json={"projectNo": ctx["projectNo"], "plateNo": plate["plateNo"]},
    ).json()
    assert r["code"] == R.ASSET_MAINT_REF_INVALID, r

    pending = client.post(
        f"{BASE}/turntable-jobs",
        headers=admin_headers,
        json={"projectNo": ctx["projectNo"], "partNo": ctx["partNo"]},
    ).json()
    assert pending["code"] == 0, pending
    # 这张作业没挂平台，守卫放行；再挂上停用平台后开工被拦
    r = client.put(
        f"{BASE}/turntable-jobs/{pending['data']['id']}",
        headers=admin_headers,
        json={"plateNo": plate["plateNo"]},
    ).json()
    assert r["code"] == R.ASSET_MAINT_REF_INVALID, r  # 编辑同样过引用校验

    r = _transition(client, admin_headers, "/plate-logs", plate["id"], "enable")
    assert r["code"] == 0 and r["data"]["status"] == "in_use", r

    # 作业完工后锁定
    r = _transition(client, admin_headers, "/turntable-jobs", job["id"], "complete")
    assert r["code"] == 0 and r["data"]["status"] == "done", r
    r = client.put(f"{BASE}/turntable-jobs/{job['id']}", headers=admin_headers, json={"remark": "x"}).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    # 不存在的平台不可引用
    r = client.post(
        f"{BASE}/turntable-jobs",
        headers=admin_headers,
        json={"projectNo": ctx["projectNo"], "plateNo": f"NOPE{SUF}"},
    ).json()
    assert r["code"] == R.ASSET_MAINT_REF_INVALID, r


def test_plate_log_referenced_by_job_cannot_be_deleted(client, admin_headers, ctx):
    plate = client.post(
        f"{BASE}/plate-logs",
        headers=admin_headers,
        json={"plateNo": f"PL2-{SUF}", "plateName": "引用保护平台"},
    ).json()["data"]
    job = client.post(
        f"{BASE}/turntable-jobs",
        headers=admin_headers,
        json={"projectNo": ctx["projectNo"], "plateNo": plate["plateNo"]},
    ).json()["data"]

    r = client.delete(f"{BASE}/plate-logs/{plate['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_INVALID_STATE, r

    r = client.delete(f"{BASE}/turntable-jobs/{job['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.delete(f"{BASE}/plate-logs/{plate['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r


# ---------------- 静态路径与列表 ----------------


def test_static_paths_counts_and_meta(client, admin_headers, ctx):
    _mk_maint_order(client, admin_headers, ctx, content=f"静态路径_{SUF}")

    r = client.get(f"{BASE}/maint-orders/counts", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert set(r["data"]) == {"all", "pending", "in_progress", "done", "delayed"}
    assert r["data"]["all"] >= 1

    r = client.get(f"{BASE}/maint-orders/meta", headers=admin_headers).json()
    assert r["code"] == 0, r
    assert r["data"]["flow"] == "ast_maint_order"
    assert {s["value"] for s in r["data"]["states"]} == {"pending", "in_progress", "done", "delayed"}
    assert "order_type" in r["data"]["options"]

    for path, states in (
        ("/fixtures", {"in_use", "maintenance", "scrapped"}),
        ("/software-licenses", {"active", "void"}),
        ("/plate-logs", {"in_use", "verified", "disabled"}),
        ("/turntable-jobs", {"pending", "in_progress", "done"}),
    ):
        r = client.get(f"{BASE}{path}/counts", headers=admin_headers).json()
        assert r["code"] == 0, (path, r)
        assert set(r["data"]) == {"all"} | states, (path, r["data"])
        r = client.get(f"{BASE}{path}/meta", headers=admin_headers).json()
        assert r["code"] == 0, (path, r)

    # 关键词检索 + 白名单外的列被忽略
    r = client.get(
        f"{BASE}/maint-orders?q=静态路径_{SUF}&filters[equipment_no]={ctx['equipmentNo']}",
        headers=admin_headers,
    ).json()
    assert r["code"] == 0 and r["data"]["total"] == 1, r
    r = client.get(f"{BASE}/maint-orders?filters[nope]=1&sort=nope:desc", headers=admin_headers).json()
    assert r["code"] == 0, r

    # 导出按当前查询串走（文件下载不被信封包）
    resp = client.post(f"{BASE}/maint-orders/export?q=静态路径_{SUF}", headers=admin_headers)
    assert resp.status_code == 200
    assert "attachment" in resp.headers.get("content-disposition", "")


def test_unreferenced_rows_can_be_deleted(client, admin_headers, ctx):
    order = _mk_maint_order(client, admin_headers, ctx)
    r = client.delete(f"{BASE}/maint-orders/{order['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r
    r = client.get(f"{BASE}/maint-orders/{order['id']}", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_NOT_FOUND, r

    lic = client.post(
        f"{BASE}/software-licenses",
        headers=admin_headers,
        json={"licenseNo": f"LIC-{SUF}-DEL", "softwareName": "待删许可"},
    ).json()["data"]
    r = client.delete(f"{BASE}/software-licenses/{lic['id']}", headers=admin_headers).json()
    assert r["code"] == 0, r

    r = client.get(f"{BASE}/maint-orders/99999999", headers=admin_headers).json()
    assert r["code"] == R.ASSET_MAINT_NOT_FOUND, r
