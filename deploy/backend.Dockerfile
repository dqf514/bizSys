# 后端镜像：uv 装依赖 → 启动时 alembic 迁移 + 种子 + uvicorn
FROM python:3.13-slim

WORKDIR /app
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1
RUN apt-get update \
    && apt-get install -y --no-install-recommends default-mysql-client \
    && rm -rf /var/lib/apt/lists/*
# 统一容器时区为东八区：后端业务时间取 datetime.now()，必须与 MySQL --default-time-zone 一致
ENV TZ=Asia/Shanghai

RUN pip install --no-cache-dir uv

COPY backend/pyproject.toml backend/uv.lock ./
RUN uv sync --frozen --no-dev

COPY backend/alembic.ini ./
COPY backend/alembic ./alembic
COPY backend/app ./app
# 变更日志数据源（Keep a Changelog）：后端解析它渲染系统内「变更日志」页
COPY CHANGELOG.md ./CHANGELOG.md

EXPOSE 8000
# 0.16.0 起 CMD **只跑 uvicorn**。
# 迁移与种子不再与启动耦合（原 `alembic upgrade head && seed && uvicorn`）：
#   · 迁移失败 → 容器退出 → `restart: unless-stopped` 无限重启循环，站点持续不可用；
#   · 多副本时并发 `alembic upgrade` 竞态。
# 发布时按 deploy/DEPLOY.md「发布顺序」显式执行：
#   docker compose -f deploy/docker-compose.yml run --rm backend alembic upgrade head
#   docker compose -f deploy/docker-compose.yml run --rm backend python -m app.seeds.init_data
# 容器重启（未重新发布）不需要迁移 —— 库结构已在库里。
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
