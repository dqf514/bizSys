"""种子 OA 表单幂等：管理员软删的种子模板不应被再次 init_data 复活（0.99.2）。"""

from __future__ import annotations

from sqlalchemy import select

from app.modules.admin.models import Dept
from app.modules.oa.models import OaForm
from app.seeds.init_data import _seed_depts, _seed_oa_forms
from app.seeds.work_apply_forms import import_work_apply_forms


def _ensure_form(db, key: str, name: str, category: str) -> OaForm:
    form = db.scalar(select(OaForm).where(OaForm.key == key).order_by(OaForm.id).limit(1))
    if form is None:
        form = OaForm(key=key, name=name, form_version=1, status="published", category=category)
        db.add(form)
        db.flush()
    return form


def test_seed_oa_forms_does_not_revive_soft_deleted(db):
    form = _ensure_form(db, "leave_application", "请假申请", "leave")
    form.deleted = form.id or 999999
    form.status = "disabled"
    db.flush()

    _seed_oa_forms(db)

    rows = db.scalars(select(OaForm).where(OaForm.key == "leave_application")).all()
    assert len(rows) == 1
    assert rows[0].deleted == form.id


def test_work_apply_seed_does_not_revive_soft_deleted(db):
    form = _ensure_form(db, "work_apply_forklift", "叉车作业申请", "work_apply")
    form.deleted = form.id or 999998
    form.status = "disabled"
    db.flush()

    import_work_apply_forms(db)

    rows = db.scalars(select(OaForm).where(OaForm.key == "work_apply_forklift")).all()
    assert len(rows) == 1
    assert rows[0].deleted == form.id
    assert db.scalar(
        select(OaForm.id).where(OaForm.key == "work_apply_forklift", OaForm.deleted == 0).limit(1)
    ) is None


def test_seed_depts_skips_soft_deleted_demo_dept(db):
    dept = db.scalar(select(Dept).where(Dept.code == "D00").limit(1))
    if dept is None:
        dept = Dept(name="总经办", code="D00")
        db.add(dept)
        db.flush()
    dept.deleted = dept.id or 999997
    db.flush()

    _seed_depts(db)

    rows = db.scalars(select(Dept).where(Dept.code == "D00")).all()
    assert len(rows) == 1
    assert rows[0].deleted == dept.id
