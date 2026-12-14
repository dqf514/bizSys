"""强检类别标准种子（B1a，0.45.0）。

资域智管系统内置 20 类强检器具的法定周期与法定机构口径，**不含个人数据**，直接移植。
幂等：按 `category_code` 跳过已存在行；管理员改过的周期 / 机构不覆盖。
"""

from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.modules.asset.metrology_models import StrongInspectStandard

_DEFAULT_ORG = "属地法定计量检定机构（省/市级计量检定测试所）"
_DEFAULT_ORG_CODE = "CMA/CNAS 授权机构"

#: (category_code, category_name, examples, cycle_months, basis)
_STANDARDS: tuple[tuple[str, str, str, int, str], ...] = (
    ("SP_PRESSURE", "压力表", "压力表、真空表、压力变送器", 6, "JJG 52 弹性元件式一般压力表、压力真空表和真空表"),
    ("SP_BALANCE", "天平", "电子天平、机械天平", 12, "JJG 1036 电子天平"),
    ("SP_SCALE", "秤", "电子秤、台秤、地磅", 12, "JJG 539 数字指示秤"),
    ("SP_BP", "血压计", "电子血压计、水银血压计", 12, "JJG 692 无创自动测量血压计"),
    ("SP_THERMO", "温度计", "玻璃温度计、双金属温度计", 12, "JJG 130 工作用玻璃液体温度计"),
    ("SP_METER", "电能表", "单相/三相电能表", 12, "JJG 596 电子式交流电能表"),
    ("SP_WATER", "水表", "冷水水表、热水水表", 24, "JJG 162 饮用冷水水表"),
    ("SP_GAS", "燃气表", "膜式燃气表", 24, "JJG 577 膜式燃气表"),
    ("SP_FUEL", "燃油表", "汽车燃油表、油耗仪", 6, "JJG 266 燃油表检定规程"),
    ("SP_FLOW", "流量计", "电磁流量计、涡轮流量计", 12, "JJG 1033 电磁流量计"),
    ("SP_TEMP", "温度二次仪表", "温度显示仪、温控仪", 12, "JJG 617 数字温度指示调节仪"),
    ("SP_SPEC", "光谱仪器", "分光光度计、光谱仪", 12, "JJG 178 紫外、可见、近红外分光光度计"),
    ("SP_PH", "酸度计", "PH 计、离子计", 12, "JJG 119 实验室 pH（酸度）计"),
    ("SP_SOUND", "声级计", "声级计、噪声分析仪", 12, "JJG 188 声级计"),
    ("SP_GLASS", "玻璃量器", "容量瓶、滴定管、移液管", 12, "JJG 196 常用玻璃量器"),
    ("SP_US", "超声检测设备", "超声波探伤仪、测厚仪", 12, "JJG 746 超声探伤仪"),
    ("SP_ECG", "心电图机", "心电图机、监护仪", 12, "JJG 1041 数字心电图机"),
    ("SP_ALCOHOL", "酒精计", "呼出气体酒精含量探测器", 12, "JJG 657 呼出气体酒精含量探测器"),
    ("SP_ODOMETER", "里程表", "车速里程表、出租车计价器", 12, "JJG 517 出租汽车计价器"),
    ("SP_OTHER", "其他强检器具", "", 12, "强制检定工作计量器具目录"),
)


def seed_strong_standards(db: Session) -> dict:
    """幂等写入强检类别标准；返回 `{created, skipped}`。"""
    created = skipped = 0
    for code, name, examples, cycle, basis in _STANDARDS:
        exists = db.scalar(
            select(StrongInspectStandard.id).where(
                StrongInspectStandard.category_code == code,
                StrongInspectStandard.deleted == 0,
            )
        )
        if exists:
            skipped += 1
            continue
        db.add(
            StrongInspectStandard(
                category_code=code,
                category_name=name,
                examples=examples,
                cycle_months=cycle,
                legal_org=_DEFAULT_ORG,
                legal_org_code=_DEFAULT_ORG_CODE,
                basis=basis,
                status="enabled",
            )
        )
        created += 1
    db.flush()
    return {"created": created, "skipped": skipped}
