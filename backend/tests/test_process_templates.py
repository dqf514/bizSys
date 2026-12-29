"""工艺模板种子 + 费率卡目录派生（模型中心 0.34.0）。

覆盖：

- 3 个内置模板（12 / 11 / 9 行，固定工期 51 / 35 / 26）幂等种子与端点出参；
- 工序行的 `phase` / `auto_docs` / 依赖 / 门禁 / 关键路径与规格逐行一致；
- 每行 `workCatalog` 始终含项目经理 / 质量工程师且**人员在前**；
- 费率卡目录由 `work_catalog` **派生**（不是第二份手工清单），保存按 `(category, name)` upsert，
  费率越界 99109、类别非法 `GENERIC_PARAM`。
"""

from __future__ import annotations

import uuid

from app.core import response as R
from app.modules.project import work_catalog

#: 模板 code → (工序行数, 固定工期合计)
EXPECTED: dict[str, tuple[int, int]] = {
    "clay_full": (12, 51),
    "showcar_mod": (11, 35),
    "prototype_part": (9, 26),
    "wt_std": (9, 17),
    "cfd_std": (8, 17),
}
PHASES = {"design", "process", "review", "ship"}


def test_templates_seeded(client, admin_headers):
    r = client.get("/api/v1/project/templates", headers=admin_headers).json()
    assert r["code"] == 0, r
    items = {t["code"]: t for t in r["data"]["items"]}
    assert set(items) == set(EXPECTED)
    for code, (count, days) in EXPECTED.items():
        assert items[code]["itemCount"] == count, code
        assert items[code]["fixedDays"] == days, code
        assert items[code]["status"] == "enabled"
        assert items[code]["projectType"] == code


def test_template_detail_rows_match_spec(client, admin_headers):
    r = client.get("/api/v1/project/templates/clay_full", headers=admin_headers).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    assert len(items) == 12
    assert [i["code"] for i in items] == [f"{n:02d}00" for n in range(1, 13)]

    first = items[0]
    assert first["name"] == "项目启动与需求确认"
    assert first["gate"] is True and first["isCritical"] is True
    assert first["phase"] == "design"

    row0800 = next(i for i in items if i["code"] == "0800")
    assert row0800["dependsOn"] == "0600,0700"
    assert row0800["autoDocs"] == ["inspection"]

    row1200 = next(i for i in items if i["code"] == "1200")
    assert row1200["autoDocs"] == ["shipment"]
    assert row1200["phase"] == "ship"

    # 阶段一律英文码（中文只做字典标签）
    assert all(i["phase"] in PHASES for i in items)

    for it in items:
        names = [c["name"] for c in it["workCatalog"]]
        assert "项目经理" in names and "质量工程师" in names
        cats = [c["category"] for c in it["workCatalog"]]
        assert cats == sorted(cats, key=lambda c: 0 if c == "person" else 1)
        assert set(cats) <= {"person", "equipment"}


def test_template_not_found(client, admin_headers):
    r = client.get("/api/v1/project/templates/nope", headers=admin_headers).json()
    assert r["code"] == R.PROJECT_TEMPLATE_NOT_FOUND, r


def test_rate_card_catalog_is_derived(client, admin_headers):
    r = client.get("/api/v1/project/rate-cards", headers=admin_headers).json()
    assert r["code"] == 0, r
    items = r["data"]["items"]
    assert items
    cats = [i["category"] for i in items]
    assert set(cats) <= {"person", "equipment"}
    assert cats == sorted(cats, key=lambda c: 0 if c == "person" else 1)
    names = {i["name"] for i in items}
    assert {"项目经理", "质量工程师", "五轴加工中心", "三坐标测量机"} <= names
    # 目录项唯一
    keys = [(i["category"], i["name"]) for i in items]
    assert len(keys) == len(set(keys))


def test_rate_card_save_upserts_and_validates(client, admin_headers):
    name = "项目经理"
    r = client.put(
        "/api/v1/project/rate-cards",
        headers=admin_headers,
        json={"items": [{"category": "person", "name": name, "hourRate": 120, "note": "测试费率"}]},
    ).json()
    assert r["code"] == 0, r
    assert r["data"]["created"] + r["data"]["updated"] == 1
    card = next(i for i in r["data"]["items"] if i["category"] == "person" and i["name"] == name)
    assert card["configured"] is True
    assert card["hourRate"] == 120

    # 再存一次是更新、不是新增（测试库跨次运行残留，所以不断言 created 一定为 1）
    r = client.put(
        "/api/v1/project/rate-cards",
        headers=admin_headers,
        json={"items": [{"category": "person", "name": name, "hourRate": 150, "note": "调价"}]},
    ).json()
    assert r["code"] == 0, r
    card = next(i for i in r["data"]["items"] if i["category"] == "person" and i["name"] == name)
    assert card["hourRate"] == 150
    assert card["note"] == "调价"

    # 费率越界 → 99109
    r = client.put(
        "/api/v1/project/rate-cards",
        headers=admin_headers,
        json={"items": [{"category": "person", "name": name, "hourRate": 999999}]},
    ).json()
    assert r["code"] == R.PROJECT_RATE_CARD_INVALID, r

    # 类别非法（法/环/测/安四维没有费率主数据）
    r = client.put(
        "/api/v1/project/rate-cards",
        headers=admin_headers,
        json={"items": [{"category": "method", "name": f"X{uuid.uuid4().hex[:4]}", "hourRate": 10}]},
    ).json()
    assert r["code"] == R.GENERIC_PARAM, r


def test_parse_catalog_tolerates_dirty_rows():
    assert work_catalog.parse_catalog(None) == []
    assert work_catalog.parse_catalog("") == []
    assert work_catalog.parse_catalog("not json") == []
    assert work_catalog.parse_catalog('{"name": "x"}') == []
    assert work_catalog.parse_catalog('[{"name": "x", "category": "method"}]') == []
    assert work_catalog.parse_catalog('[{"name": "", "category": "person"}]') == []
    assert work_catalog.parse_catalog('[{"name": "x", "category": "person"}, "junk"]') == [
        {"name": "x", "category": "person"}
    ]
