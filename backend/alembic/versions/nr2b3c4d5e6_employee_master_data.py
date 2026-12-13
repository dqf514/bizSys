"""员工主数据单一真相源（0.31.0）

`sys_user` 与 `hr_employee` 重叠 7 个业务字段，此前只同步 `employee_no` / `hire_date`，
其余 5 个（`name` / `dept_id` / `mobile` / `email` / `status`）各写各的、会漂移。
本次把 **HR 档案定为唯一真相源**：

1. **回填**（只补空、不覆盖）：档案侧为空的派生字段，用账号侧存量值补上 ——
   单点真相源不该以丢数据为代价（「先建账号后建档案并绑定」的存量场景）。
2. **派生**：档案 → 账号（`name` / `dept_id` / `mobile` / `email` / `employee_no` / `hire_date`）。
3. **部门冗余列与任职对齐**：`sys_user.dept_name` 由 `sys_dept` 派生；`sys_user_dept.is_primary`
   与档案部门对齐（审批引擎的 `DEPT_LEADER` / `SUPERVISOR_CHAIN` 读的是任职表）。

`status` **刻意不收敛** —— 账号状态（enabled / disabled / locked）由账号生命周期与人事事务
（离职禁号 / 返聘恢复）维护，语义与档案 `status`（档案启用与否）不同。

`employee_no` 回填带唯一性保护：账号工号已被**另一份**档案占用时不回填（避免撞唯一键），
该账号的工号会在第 2 步被档案的空值覆盖 —— 属于已知取舍，宁可丢一个冗余副本也不撞键。

Revision ID: nr2b3c4d5e6
Revises: nq2b3c4d5e6
Create Date: 2026-12-13
"""

from alembic import op

revision = "nr2b3c4d5e6"
down_revision = "nq2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # 1) 回填档案空值（只补空，不覆盖档案已有值）
    #    `taken` **不过滤软删行** —— `hr_employee.employee_no` 的唯一索引覆盖软删数据，
    #    回填一个已被（哪怕已软删的）其它档案占用的工号会直接撞唯一键
    op.execute(
        """
        UPDATE hr_employee e
        JOIN sys_user u ON u.id = e.user_id
        LEFT JOIN (
            SELECT employee_no FROM hr_employee WHERE employee_no <> ''
        ) taken ON taken.employee_no = u.employee_no
        SET e.name = IF(e.name IS NULL OR e.name = '', IFNULL(u.name, ''), e.name),
            e.mobile = IF(e.mobile IS NULL OR e.mobile = '', IFNULL(u.mobile, ''), e.mobile),
            e.email = IF(e.email IS NULL OR e.email = '', IFNULL(u.email, ''), e.email),
            e.employee_no = IF(
                (e.employee_no IS NULL OR e.employee_no = '') AND taken.employee_no IS NULL,
                IFNULL(u.employee_no, ''),
                e.employee_no
            ),
            e.dept_id = IF(e.dept_id IS NULL, u.dept_id, e.dept_id),
            e.hire_date = IF(e.hire_date IS NULL, u.hire_date, e.hire_date)
        WHERE e.deleted = 0 AND e.user_id IS NOT NULL
        """
    )

    # 2) 派生：档案 → 账号
    op.execute(
        """
        UPDATE sys_user u
        JOIN hr_employee e ON e.user_id = u.id AND e.deleted = 0
        SET u.name = IF(e.name IS NULL OR e.name = '', u.name, e.name),
            u.mobile = IFNULL(e.mobile, ''),
            u.email = IFNULL(e.email, ''),
            u.employee_no = IFNULL(e.employee_no, ''),
            u.hire_date = e.hire_date,
            u.dept_id = e.dept_id
        WHERE u.deleted = 0
        """
    )

    # 3a) 部门冗余列由 sys_dept 派生（只动绑了档案的账号）
    op.execute(
        """
        UPDATE sys_user u
        JOIN hr_employee e ON e.user_id = u.id AND e.deleted = 0
        LEFT JOIN sys_dept d ON d.id = u.dept_id AND d.deleted = 0
        SET u.dept_name = IFNULL(d.name, '')
        WHERE u.deleted = 0
        """
    )

    # 3b) 主部门任职对齐：档案部门对应任职 is_primary=1，其余清 0
    op.execute(
        """
        UPDATE sys_user_dept m
        JOIN hr_employee e ON e.user_id = m.user_id AND e.deleted = 0
        SET m.is_primary = IF(e.dept_id IS NOT NULL AND m.dept_id = e.dept_id, 1, 0)
        WHERE m.deleted = 0
        """
    )

    # 3c) 档案部门对应的任职行被**软删** → 复活为主部门任职。
    #     `sys_user_dept` 的唯一键是 (user_id, dept_id) 且**不含 deleted**，所以不能直接补插
    #     （会撞唯一键），只能把这一行复活。
    op.execute(
        """
        UPDATE sys_user_dept m
        JOIN hr_employee e ON e.user_id = m.user_id AND e.deleted = 0
        SET m.deleted = 0, m.is_primary = 1, m.update_time = NOW()
        WHERE m.deleted != 0
          AND e.dept_id IS NOT NULL
          AND m.dept_id = e.dept_id
        """
    )

    # 3d) 档案部门完全没有任职行时补一条主部门任职
    op.execute(
        """
        INSERT INTO sys_user_dept
            (user_id, dept_id, is_primary, is_leader, create_time, update_time, version, deleted)
        SELECT e.user_id, e.dept_id, 1, 0, NOW(), NOW(), 0, 0
        FROM hr_employee e
        JOIN sys_user u ON u.id = e.user_id AND u.deleted = 0
        WHERE e.deleted = 0
          AND e.user_id IS NOT NULL
          AND e.dept_id IS NOT NULL
          AND NOT EXISTS (
              SELECT 1 FROM (SELECT user_id, dept_id FROM sys_user_dept) x
              WHERE x.user_id = e.user_id AND x.dept_id = e.dept_id
          )
        """
    )


def downgrade() -> None:
    # 纯数据收敛，不可逆（也不应把账号改回「各写各的」）
    pass
