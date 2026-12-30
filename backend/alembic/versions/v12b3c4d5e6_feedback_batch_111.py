"""0.111.0 线上反馈批次：评审参与人分类两列、OA 同步终态对齐、差旅按外出人员组织解析、月度考核分数字段。

Revision ID: v12b3c4d5e6
Revises: u12b3c4d5e6
Create Date: 2026-12-31
"""

import json
from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy import text

from alembic import op

revision: str = "v12b3c4d5e6"
down_revision: str | None = "u12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _parse_obj(raw: object) -> dict:
    if isinstance(raw, dict):
        return dict(raw)
    if not raw:
        return {}
    try:
        data = json.loads(str(raw))
    except (TypeError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def upgrade() -> None:
    op.add_column(
        "prj_review",
        sa.Column("customer_participants", sa.String(500), nullable=False, server_default=""),
    )
    op.add_column(
        "prj_review",
        sa.Column("internal_participant_ids", sa.String(500), nullable=False, server_default=""),
    )

    conn = op.get_bind()

    # 1. 存量不一致修复：审批实例已终态，但 OA 单据仍是 running（此前 _dispatch_flow 覆盖回 running 所致）
    conn.execute(
        text(
            """
            UPDATE oa_instance o
            JOIN approval_instance f ON f.id = o.flow_instance_id
            SET o.status = f.status,
                o.finished_at = COALESCE(o.finished_at, f.finished_at, NOW()),
                o.update_time = NOW()
            WHERE o.status = 'running' AND o.deleted = 0
              AND f.status IN ('approved', 'rejected', 'withdrawn')
            """
        )
    )

    # 2. 差旅申请 / 差旅费报销流程：未指定具体人的「直接部门负责人」节点按表单「外出人员 / 报销人」解析负责人
    form_label_map = {
        "wc_travel_apply": ("外出人员", "出差人员"),
        "wc_travel_apply_dept": ("外出人员", "出差人员"),
        "wc_travel_expense": ("报销人", "外出人员"),
    }
    travel_forms = conn.execute(
        text(
            "SELECT id, `key`, schema_json, flow_definition_id FROM oa_form "
            "WHERE `key` IN ('wc_travel_apply', 'wc_travel_apply_dept', 'wc_travel_expense') "
            "AND status = 'published' AND deleted = 0"
        )
    ).all()
    for _fid, fkey, schema_json, flow_def_id in travel_forms:
        fields = _parse_obj(schema_json).get("fields") or []
        if not isinstance(fields, list):
            continue
        user_fields = [f for f in fields if isinstance(f, dict) and f.get("type") == "user" and f.get("key")]
        labels = form_label_map.get(str(fkey), ("外出人员", "报销人"))
        traveler = next(
            (f for label in labels for f in user_fields if label in str(f.get("label") or "")),
            user_fields[0] if user_fields else None,
        )
        if not traveler:
            continue
        ukey = str(traveler["key"])
        def_ids: set[int] = set()
        if flow_def_id:
            def_ids.add(int(flow_def_id))
        for (did,) in conn.execute(
            text("SELECT id FROM approval_definition WHERE code = :code AND enabled = 1 AND deleted = 0"),
            {"code": f"{fkey}_approve"},
        ).all():
            def_ids.add(int(did))
        for did in def_ids:
            conn.execute(
                text(
                    "UPDATE approval_node SET approver_value = :aval, update_time = NOW() "
                    "WHERE definition_id = :did AND approver_type = 'DEPT_LEADER' AND node_type = 'approval' "
                    "AND deleted = 0 AND (approver_value IS NULL OR approver_value = '')"
                ),
                {"aval": f"form:{ukey}", "did": did},
            )

    # 3. 月度考核模板：新增「考核分数」字段（填报隐藏、考核人节点可编辑必填、限制 0-100 数字）
    review_forms = conn.execute(
        text(
            "SELECT id, schema_json, flow_definition_id FROM oa_form "
            "WHERE `key` = 'wc_staff_monthly_review' AND status = 'published' AND deleted = 0"
        )
    ).all()
    review_def_ids: set[int] = set()
    for fid, schema_json, flow_def_id in review_forms:
        schema = _parse_obj(schema_json)
        fields = schema.get("fields")
        if not isinstance(fields, list):
            continue
        score_field = next((f for f in fields if isinstance(f, dict) and f.get("key") == "score"), None)
        if score_field is None:
            last_section = str(fields[-1].get("sectionId") or fields[-1].get("section_id") or "sec_main")
            score_field = {
                "id": "score",
                "key": "score",
                "label": "考核分数",
                "type": "number",
                "required": False,
                "visible": True,
                "sectionId": last_section,
                "span": 12,
                "options": [],
                "props": {},
            }
            fields.append(score_field)
        props = score_field.get("props") if isinstance(score_field.get("props"), dict) else {}
        props["min"] = 0
        props["max"] = 100
        props.setdefault("precision", 1)
        props["applyHidden"] = True
        score_field["props"] = props
        score_field["type"] = "number"
        score_field["label"] = score_field.get("label") or "考核分数"
        schema["fields"] = fields
        conn.execute(
            text("UPDATE oa_form SET schema_json = :sj, update_time = NOW() WHERE id = :id"),
            {"sj": json.dumps(schema, ensure_ascii=False), "id": fid},
        )
        if flow_def_id:
            review_def_ids.add(int(flow_def_id))
    for (did,) in conn.execute(
        text(
            "SELECT id FROM approval_definition "
            "WHERE code = 'wc_staff_monthly_review_approve' AND enabled = 1 AND deleted = 0"
        )
    ).all():
        review_def_ids.add(int(did))

    for did in review_def_ids:
        nodes = conn.execute(
            text(
                "SELECT id, field_permissions, field_node_required FROM approval_node "
                "WHERE definition_id = :did AND deleted = 0 AND node_type = 'approval' "
                "AND (approver_type = 'FORM_USER' OR node_name LIKE '%评分%')"
            ),
            {"did": did},
        ).all()
        for nid, perms_raw, req_raw in nodes:
            perms = _parse_obj(perms_raw)
            perms["score"] = "editable"
            req = _parse_obj(req_raw)
            req["score"] = True
            conn.execute(
                text(
                    "UPDATE approval_node SET field_permissions = :fp, field_node_required = :nr, "
                    "update_time = NOW() WHERE id = :nid"
                ),
                {"fp": json.dumps(perms, ensure_ascii=False), "nr": json.dumps(req, ensure_ascii=False), "nid": nid},
            )


def downgrade() -> None:
    op.drop_column("prj_review", "internal_participant_ids")
    op.drop_column("prj_review", "customer_participants")
