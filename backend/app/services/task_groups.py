"""任务类型 → 角色分组（单一来源，0.33.0）。

此前 `task/extension.py` 与 `project/service.py` 各抄了一份 `TYPE_TO_GROUP` / `GROUP_CN`：
两份一旦漂移，同一个任务在**任务列表的分组可见性**（`task:group:<组>` 权限点）与
**项目甘特的分组**里就会落到不同的桶。现在只在这里定义，两个域都从这里 import。

放在 `app/services/`（跨域服务，不属于任何模块）而不是任务域内，
是为了不让项目域为了两个字典反向依赖任务域的 service。
"""

#: 任务类型 → 角色分组（未登记的类型按类型本身归组，见 `role_group_of`）
TYPE_TO_GROUP = {
    "sim": "sim",
    "simulation": "sim",
    "cfd": "sim",
    "model": "model",
    "modeling": "model",
    "test": "test",
    "windtunnel": "test",
    "wind_tunnel": "test",
    "testing": "test",
    "experiment": "test",
    "outsource": "outsource",
    "outsourcing": "outsource",
}

GROUP_CN = {
    "sim": "仿真",
    "model": "模型",
    "test": "试验",
    "outsource": "委外",
}


def role_group_of(task_type: str) -> str:
    """任务类型 → 角色分组（未登记的类型按类型本身归组）。"""
    key = (task_type or "").strip().lower()
    return TYPE_TO_GROUP.get(key, key)
