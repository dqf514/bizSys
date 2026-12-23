"""全面审查整改第三批回归：生产初始密码、会话时区一致、ORM 乐观锁。"""

from datetime import datetime
from uuid import uuid4

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm.exc import StaleDataError

from app.core.db import SessionLocal
from app.modules.admin.models import Dept


def test_prod_initial_admin_password_never_default(monkeypatch):
    from app.core.config import settings
    from app.seeds.init_data import _admin_initial_password

    monkeypatch.setattr(settings, "env", "prod")
    monkeypatch.setattr(settings, "admin_initial_password", "")
    p1 = _admin_initial_password()
    p2 = _admin_initial_password()
    assert p1 != "Admin@123456" and len(p1) >= 20 and p1 != p2

    monkeypatch.setattr(settings, "admin_initial_password", "Admin@123456")
    assert _admin_initial_password() != "Admin@123456"

    monkeypatch.setattr(settings, "admin_initial_password", "StrongProdAdmin#2026")
    assert _admin_initial_password() == "StrongProdAdmin#2026"

    monkeypatch.setattr(settings, "env", "dev")
    monkeypatch.setattr(settings, "admin_initial_password", "")
    assert _admin_initial_password() == "Admin@123456"


def test_mysql_session_timezone_matches_python_clock(db):
    db_now = db.scalar(select(func.now()))
    py_now = datetime.now()
    diff = abs((db_now - py_now).total_seconds())
    assert diff < 5, f"MySQL 会话时钟与 Python 时钟相差 {diff:.1f}s"


def test_orm_optimistic_lock_blocks_stale_session_update():
    sfx = uuid4().hex[:8]
    s1 = SessionLocal()
    s2 = SessionLocal()
    dept_id = None
    try:
        d = Dept(code=f"OL_{sfx}", name="初始名", status="enabled")
        s1.add(d)
        s1.commit()
        dept_id = d.id

        a = s1.get(Dept, dept_id)
        b = s2.get(Dept, dept_id)
        assert a.version == b.version
        a.name = "事务一"
        s1.commit()

        b.name = "事务二"
        with pytest.raises(StaleDataError):
            s2.commit()
        s2.rollback()
    finally:
        s1.rollback()
        s2.rollback()
        if dept_id:
            s1.query(Dept).filter(Dept.id == dept_id).delete()
            s1.commit()
        s1.close()
        s2.close()
