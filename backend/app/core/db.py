"""SQLAlchemy Engine / Session（同步驱动 + FastAPI 线程池，见 ADR-0001）。"""

import re
from collections.abc import Generator

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.core.config import settings


class Base(DeclarativeBase):
    pass


def _ensure_utf8mb4(url: str) -> str:
    """历史教训：连接缺 charset 时 pymysql 默认 latin1，中文双编码落库成 mojibake。"""
    if "charset=" not in url:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}charset=utf8mb4"
    return url


_TZ_RE = re.compile(r"^[+-]\d{2}:\d{2}$")


def _local_tz_offset() -> str:
    from datetime import datetime

    off = datetime.now().astimezone().strftime("%z")
    return f"{off[:3]}:{off[3:]}" if len(off) == 5 else "+08:00"


def _session_tz() -> str:
    tz = (settings.db_timezone or "").strip()
    return tz if _TZ_RE.fullmatch(tz) else _local_tz_offset()


@event.listens_for(Engine, "connect")
def _set_mysql_session_timezone(dbapi_connection, connection_record):
    """对所有新建 MySQL DBAPI 连接统一 SET session time_zone（应用、Alembic、测试引擎全覆盖）。"""
    if type(dbapi_connection).__module__.startswith("pymysql"):
        cur = dbapi_connection.cursor()
        try:
            cur.execute(f"SET time_zone = '{_session_tz()}'")
        finally:
            cur.close()


engine = create_engine(
    _ensure_utf8mb4(settings.db_url),
    pool_pre_ping=True,
    pool_size=20,
    max_overflow=30,
    pool_recycle=3600,
    future=True,
)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False, future=True)


def get_db() -> Generator[Session]:
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()
