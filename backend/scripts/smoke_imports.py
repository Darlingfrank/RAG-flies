#!/usr/bin/env python3
"""import 冒烟测试: 逐个导入项目内所有模块，捕获 ImportError / 拼写错误。

用法:
    uv run python scripts/smoke_imports.py
退出码 0 = 全部通过, 1 = 有模块导入失败。
"""

from __future__ import annotations

import importlib
import sys
import traceback
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent
APP = BACKEND / "app"


def discover_modules() -> list[str]:
    """把 app/ 下的 .py 文件转成模块名。"""
    mods: set[str] = set()
    for py in APP.rglob("*.py"):
        if "__pycache__" in py.parts:
            continue
        rel = py.relative_to(BACKEND)
        # app/core/config.py -> app.core.config
        # app/core/__init__.py -> app.core
        parts = list(rel.with_suffix("").parts)
        if parts[-1] == "__init__":
            parts = parts[:-1]
        if parts:
            mods.add(".".join(parts))
    return sorted(mods)


def main() -> int:
    sys.path.insert(0, str(BACKEND))
    modules = discover_modules()

    print(f"发现 {len(modules)} 个模块, 开始逐一导入\n")

    failed: list[tuple[str, str]] = []
    for name in modules:
        try:
            importlib.import_module(name)
            print(f"  OK    {name}")
        except Exception as exc:  # noqa: BLE001 - 冒烟测试就是要抓全部异常
            print(f"  FAIL  {name}")
            print(f"        {type(exc).__name__}: {exc}")
            failed.append((name, traceback.format_exc()))

    print()
    if failed:
        print("=" * 66)
        print(f"{len(failed)} 个模块导入失败")
        print("=" * 66)
        for name, tb in failed:
            print(f"\n--- {name} ---")
            print(tb)
        return 1

    print(f"全部 {len(modules)} 个模块导入成功")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
