from logging.config import fileConfig

from sqlalchemy import engine_from_config, pool

from alembic import context

# 全站统一附件表（0.30.0）—— 不在任何模块域下，必须显式导入
from app.common import attachments as common_attachments  # noqa: F401
from app.core.config import settings
from app.core.db import Base

# 导入全部含表模型，保证 autogenerate 可见
from app.modules.admin import models as admin_models  # noqa: F401
from app.modules.aicenter import models as aicenter_models  # noqa: F401
from app.modules.approval import models as approval_models  # noqa: F401
from app.modules.asset import models as asset_models  # noqa: F401
from app.modules.asset import equipment_models  # noqa: F401
from app.modules.asset import maint_models as asset_maint_models  # noqa: F401
from app.modules.asset import metrology_models as asset_metrology_models  # noqa: F401
from app.modules.asset import compliance_models as asset_compliance_models  # noqa: F401
from app.modules.asset import resource_models as asset_resource_models  # noqa: F401
from app.modules.auth import models as auth_models  # noqa: F401
from app.modules.contract import models as contract_models  # noqa: F401
from app.modules.crm import models as crm_models  # noqa: F401
from app.modules.digitalasset import models as digitalasset_models  # noqa: F401
from app.modules.ehs import models as ehs_models  # noqa: F401
from app.modules.finance import models as finance_models  # noqa: F401
from app.modules.feedback import models as feedback_models  # noqa: F401
from app.modules.hr import models as hr_models  # noqa: F401
from app.modules.integration import models as integration_models  # noqa: F401
from app.modules.knowledge import models as knowledge_models  # noqa: F401
from app.modules.mes import models as mes_models  # noqa: F401
from app.modules.modelcenter import models as modelcenter_models  # noqa: F401
from app.modules.oa import models as oa_models  # noqa: F401
from app.modules.opsitem import models as opsitem_models  # noqa: F401
from app.modules.portal import models as portal_models  # noqa: F401
from app.modules.procurement import models as procurement_models  # noqa: F401
from app.modules.production import models as production_models  # noqa: F401
from app.modules.project import models as project_models  # noqa: F401
from app.modules.quality import models as quality_models  # noqa: F401
from app.modules.recycle import models as recycle_models  # noqa: F401
from app.modules.report import models as report_models  # noqa: F401
from app.modules.safety import models as safety_models  # noqa: F401
from app.modules.sales import models as sales_models  # noqa: F401
from app.modules.settings import models as settings_models  # noqa: F401
from app.modules.task import models as task_models  # noqa: F401
from app.modules.visitor import models as visitor_models  # noqa: F401

config = context.config
config.set_main_option("sqlalchemy.url", settings.db_url)

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata

# 字段注释仅作文档用途（早期手写迁移与 model comment 存在文案差异），autogenerate/check 聚焦结构、类型、可空性与约束。
AUTOGENERATE_PLUGINS = ["*", "~alembic.autogenerate.comments"]


def run_migrations_offline() -> None:
    context.configure(
        url=settings.db_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
        autogenerate_plugins=AUTOGENERATE_PLUGINS,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = engine_from_config(
        config.get_section(config.config_ini_section, {}),
        prefix="sqlalchemy.",
        poolclass=pool.NullPool,
    )
    with connectable.connect() as connection:
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            compare_type=True,
            autogenerate_plugins=AUTOGENERATE_PLUGINS,
        )
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
