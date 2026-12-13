"""模型中心 22 条编号规则（0.34.0）。

口径：格式统一为「前缀-两位年-四位流水」→ `AF-26-0001`（`separator="-"`、`year_digits=2`、
`seq_len=4`、`reset_cycle="yearly"`）。前缀与既有 37 条逐一核对过无冲突 ——
`SC` 已被排程占用（扫描比对用 `SM`）、`SH` 已被访客交接占用（发运用 `FY`）。
门禁流水（`AC`）与所有物理 / 工件编码**不发号**，所以不在清单里。
"""

from __future__ import annotations

import re

from app.services.numbering import next_no, resolve_rule

#: (biz_type, 前缀) —— 20 条基础规则
MC_RULES: list[tuple[str, str]] = [
    ("asset_file", "AF"),
    ("scan_check", "SM"),
    ("clay_batch", "CB"),
    ("work_order", "WO"),
    ("qms_inspection", "QC"),
    ("change_request", "ECR"),
    ("am_job", "AM"),
    ("coat_job", "CJ"),
    ("kitting", "KT"),
    ("outsourcing", "OS"),
    ("maint_order", "MT"),
    ("turntable_job", "TT"),
    ("nonconformity", "NCR"),
    ("capa", "CAPA"),
    ("internal_audit", "IA"),
    ("shipment", "FY"),
    ("destroy_record", "DS"),
    ("oven_record", "OV"),
    ("waste_record", "WR"),
    ("energy_record", "ER"),
]

#: 2 条分类规则（category_key）
MC_CATEGORY_RULES: list[tuple[str, str, str]] = [
    ("qms_inspection", "iqc", "IQC"),
    ("customer", "supplier", "SUP"),
]


def test_mc_rules_seeded_with_uniform_format(db):
    for biz_type, prefix in MC_RULES:
        rule = resolve_rule(db, biz_type)
        assert rule is not None, biz_type
        assert rule.prefix == prefix, biz_type
        assert rule.separator == "-"
        assert rule.year_digits == 2
        assert rule.month_digits == 0 and rule.day_digits == 0
        assert rule.seq_len == 4
        assert rule.reset_cycle == "yearly"

    for biz_type, category, prefix in MC_CATEGORY_RULES:
        rule = resolve_rule(db, biz_type, category)
        assert rule is not None, f"{biz_type}/{category}"
        assert rule.prefix == prefix


def test_mc_prefixes_are_unique():
    prefixes = [p for _, p in MC_RULES] + [p for _, _, p in MC_CATEGORY_RULES]
    assert len(prefixes) == len(set(prefixes)) == 22


def test_next_no_shape_and_monotonic(db):
    first = next_no(db, "asset_file")
    assert re.fullmatch(r"AF-\d{2}-\d{4}", first), first
    second = next_no(db, "asset_file")
    assert int(second[-4:]) == int(first[-4:]) + 1


def test_category_rule_takes_precedence(db):
    assert next_no(db, "qms_inspection", "iqc").startswith("IQC-")
    assert next_no(db, "qms_inspection").startswith("QC-")
