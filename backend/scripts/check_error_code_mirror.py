#!/usr/bin/env python3
"""错误码镜像静态比对（后端 `app/core/response.py` <-> 前端 `src/api/types.ts`）。

背景（P2）：CLAUDE.md 写着「新增业务错误码必须同时在两侧登记」，但**零强制** ——
`frontend/src/api/types.ts` 里的 8 个 `*_ERR` 常量共 47 个码**全仓零 import（100% 死代码）**，
后端 146 个码里 99 个未镜像；真正生效的只有 `http.ts` 里硬编码的 `20001` / `20007` / `96004`。
也就是说这条规则目前**没有任何机械校验**，靠人记。

本脚本做两件事：

1. **镜像比对** —— 解析后端 `response.py` 的模块级整型常量（排除 `DEFAULT_MESSAGES`
   字典与函数），解析前端 `types.ts` 里的 `export const X = <number>` / `X: <number>`，
   输出三张清单：后端独有（未镜像）、前端独有（后端已删/改名）、值冲突（同名不同值）。
2. **后端自检** —— 断言「错误码常量值唯一」+「`DEFAULT_MESSAGES` 全覆盖」。

退出码：0 = 一致；1 = 有差异（CI 可用 `--strict` 之外的默认行为直接失败）。

用法::

    python backend/scripts/check_error_code_mirror.py
    python backend/scripts/check_error_code_mirror.py --json
    python backend/scripts/check_error_code_mirror.py --allow-missing   # 只报前端独有的与值冲突

**注意**：本脚本**只读**，不改任何文件；也不 import 后端包（纯 AST/正则），
因此可以在没有安装依赖的环境里跑。
"""

from __future__ import annotations

import argparse
import ast
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BACKEND_RESPONSE = ROOT / "backend" / "app" / "core" / "response.py"
FRONTEND_TYPES = ROOT / "frontend" / "src" / "api" / "types.ts"

#: 后端里不是「错误码」的模块级整型常量（避免误报）
BACKEND_SKIP_NAMES = {"OK"}

#: 前端里与错误码无关的数字常量（避免误报）
_FRONTEND_NAME_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
_FRONTEND_NUM_RE = re.compile(
    r"""^\s*(?:export\s+)?const\s+(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*(?::\s*[^=]+)?=\s*(?P<value>-?\d+)\s*;?\s*$"""
)
_FRONTEND_OBJ_NUM_RE = re.compile(r"""^\s*(?P<name>[A-Za-z_][A-Za-z0-9_]*)\s*:\s*(?P<value>-?\d+)\s*,?\s*$""")


def parse_backend(path: Path) -> tuple[dict[str, int], dict[int, str], list[str]]:
    """返回 (常量名→值, DEFAULT_MESSAGES 的键集合, 重复值列表)。"""
    tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
    codes: dict[str, int] = {}
    dup_values: list[str] = []
    seen: dict[int, str] = {}
    default_keys: set[int] = set()
    default_name_keys: set[str] = set()

    for node in tree.body:
        targets: list[ast.expr] = []
        value: ast.expr | None = None
        if isinstance(node, ast.Assign):
            targets, value = list(node.targets), node.value
        elif isinstance(node, ast.AnnAssign):
            targets, value = [node.target], node.value
        if not targets or value is None:
            continue

        # DEFAULT_MESSAGES: dict[int, str] = { GENERIC_PARAM: "...", ... }
        # 键是**常量名**而不是整数字面量，所以要先收集 codes 再解析。
        if any(isinstance(t, ast.Name) and t.id == "DEFAULT_MESSAGES" for t in targets):
            if isinstance(value, ast.Dict):
                for k in value.keys:
                    if isinstance(k, ast.Constant) and isinstance(k.value, int):
                        default_keys.add(int(k.value))
                    elif isinstance(k, ast.Name):
                        default_name_keys.add(k.id)
            continue

        # 形如 `NAME = 12345` / `NAME: int = 12345`
        for target in targets:
            if not isinstance(target, ast.Name) or target.id in BACKEND_SKIP_NAMES:
                continue
            if not (isinstance(value, ast.Constant) and isinstance(value.value, int)):
                continue
            if isinstance(value.value, bool):
                continue
            codes[target.id] = int(value.value)
            if int(value.value) in seen:
                dup_values.append(f"{seen[int(value.value)]} / {target.id} = {value.value}")
            else:
                seen[int(value.value)] = target.id
    # DEFAULT_MESSAGES 的键是常量名 → 解析成值
    for name in default_name_keys:
        if name in codes:
            default_keys.add(codes[name])
    return codes, {k: "" for k in default_keys}, dup_values


def parse_frontend(path: Path) -> dict[str, int]:
    """从 types.ts 里抓 `const NAME = 123` / `NAME: 123,`（只取全大写下划线名）。"""
    out: dict[str, int] = {}
    if not path.exists():
        return out
    for line in path.read_text(encoding="utf-8").splitlines():
        m = _FRONTEND_NUM_RE.match(line) or _FRONTEND_OBJ_NUM_RE.match(line)
        if not m:
            continue
        name = m.group("name")
        if not _FRONTEND_NAME_RE.match(name):
            continue
        try:
            out[name] = int(m.group("value"))
        except ValueError:
            continue
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="错误码镜像比对（后端 response.py <-> 前端 types.ts）")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出")
    ap.add_argument("--allow-missing", action="store_true", help="后端未镜像不算失败（只报冲突与前端独有）")
    args = ap.parse_args()

    if not BACKEND_RESPONSE.exists():
        print(f"找不到后端文件：{BACKEND_RESPONSE}", file=sys.stderr)
        return 2

    backend, default_keys, dup_values = parse_backend(BACKEND_RESPONSE)
    frontend = parse_frontend(FRONTEND_TYPES)

    backend_values = set(backend.values())
    frontend_values = set(frontend.values())

    # 后端独有（前端没有同名常量，且值也没出现在前端任何常量里）
    missing_in_frontend = sorted(
        (name for name in backend if name not in frontend and backend[name] not in frontend_values),
        key=lambda n: backend[n],
    )
    # 前端独有（后端没有同名常量）
    extra_in_frontend = sorted(
        (name for name in frontend if name not in backend),
        key=lambda n: frontend[n],
    )
    # 同名不同值
    value_conflicts = sorted(
        f"{name}: 后端 {backend[name]} ≠ 前端 {frontend[name]}"
        for name in backend
        if name in frontend and backend[name] != frontend[name]
    )
    # DEFAULT_MESSAGES 覆盖
    no_default_message = sorted(v for v in backend_values if v not in default_keys)

    report = {
        "backendCodes": len(backend),
        "frontendCodes": len(frontend),
        "backendOnly": [{"name": n, "value": backend[n]} for n in missing_in_frontend],
        "frontendOnly": [{"name": n, "value": frontend[n]} for n in extra_in_frontend],
        "valueConflicts": value_conflicts,
        "duplicateBackendValues": dup_values,
        "missingDefaultMessages": [
            {"name": n, "value": backend[n]} for n in sorted(backend) if backend[n] in no_default_message
        ],
    }

    if args.json:
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print("=" * 72)
        print(f"后端错误码 {len(backend)} 个（{BACKEND_RESPONSE.relative_to(ROOT)}）")
        print(f"前端镜像   {len(frontend)} 个（{FRONTEND_TYPES.relative_to(ROOT)}）")
        print("=" * 72)
        print(f"\n[1] 后端有、前端无（未镜像）—— {len(missing_in_frontend)} 个")
        for n in missing_in_frontend:
            print(f"    {backend[n]:>6}  {n}")
        print(f"\n[2] 前端有、后端无（后端已删/改名）—— {len(extra_in_frontend)} 个")
        for n in extra_in_frontend:
            print(f"    {frontend[n]:>6}  {n}")
        print(f"\n[3] 同名不同值 —— {len(value_conflicts)} 个")
        for line in value_conflicts:
            print(f"    {line}")
        print(f"\n[4] 后端错误码值重复 —— {len(dup_values)} 个")
        for line in dup_values:
            print(f"    {line}")
        print(f"\n[5] 缺 DEFAULT_MESSAGES 文案 —— {len(report['missingDefaultMessages'])} 个")
        for item in report["missingDefaultMessages"]:
            print(f"    {item['value']:>6}  {item['name']}")

    failed = bool(value_conflicts or dup_values or report["missingDefaultMessages"])
    if not args.allow_missing and (missing_in_frontend or extra_in_frontend):
        failed = True
    if not args.json:
        print("\n" + ("[FAIL] 存在差异" if failed else "[OK] 一致"))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
