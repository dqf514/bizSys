"""NDA 只追加触发器放行撤销状态流转（修复迁移库 revoke_nda 10005）

Revision ID: j12b3c4d5e6
Revises: i12b3c4d5e6
Create Date: 2026-12-24

nk2b3c4d5e6 给 `vis_nda` 建了禁止一切 UPDATE 的触发器，而业务撤销接口
`POST /visitor/nda/{nid}/revoke` 需要把 `status` 置为 `revoked` —— 在 alembic
迁移库上撤销恒报 10005（测试库走 `create_all` 无触发器所以从未暴露）。

本迁移把 UPDATE 触发器收紧为「仅允许 `signed/expired → revoked` 且其余所有证据
列 `<=>` NULL-safe 完全不变（仅 `update_time` 可变）」，其余 UPDATE 仍 SQLSTATE 45000 拒绝。
`no_delete` 触发器保持原样不动。
"""

from collections.abc import Sequence

from alembic import op

revision: str = "j12b3c4d5e6"
down_revision: str | None = "i12b3c4d5e6"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_IMMUTABLE_COLS = (
    "id",
    "create_time",
    "create_by",
    "version",
    "deleted",
    "nda_no",
    "title",
    "template",
    "visitor_name",
    "visitor_company",
    "signer_title",
    "id_no",
    "signed_at",
    "signature_data",
    "evidence_hash",
    "ip",
    "signed_by_id",
    "signed_by_name",
    "signed_ip",
    "sign_alg",
    "sign_version",
    "valid_from",
    "valid_to",
    "visit_id",
    "staff_id",
    "remark",
)


def _select_body(trigger_sql: str) -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_vis_nda_no_update")
    op.execute(trigger_sql)


def _revoke_trigger_sql() -> str:
    unchanged = "\n      AND ".join(f"OLD.{c} <=> NEW.{c}" for c in _IMMUTABLE_COLS)
    return (
        "CREATE TRIGGER trg_vis_nda_no_update BEFORE UPDATE ON vis_nda "
        "FOR EACH ROW IF NOT (\n"
        "      OLD.status IN ('signed', 'expired') AND NEW.status = 'revoked'\n"
        f"      AND {unchanged}\n"
        "    ) THEN\n"
        "      SIGNAL SQLSTATE '45000' "
        "SET MESSAGE_TEXT = 'vis_nda immutable evidence: only status revoke is allowed';\n"
        "    END IF"
    )


_STRICT_TRIGGER_SQL = (
    "CREATE TRIGGER trg_vis_nda_no_update BEFORE UPDATE ON vis_nda "
    "FOR EACH ROW SIGNAL SQLSTATE '45000' "
    "SET MESSAGE_TEXT = 'vis_nda 是只追加的合规留痕表，禁止 UPDATE'"
)


def upgrade() -> None:
    _select_body(_revoke_trigger_sql())


def downgrade() -> None:
    _select_body(_STRICT_TRIGGER_SQL)
