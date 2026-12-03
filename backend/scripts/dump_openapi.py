"""把后端 OpenAPI 描述导出为静态 JSON，供前端生成 SDK。

为什么不用 HTTP 拉取：
    前端 `npm run gen:api` 若依赖后端在 8000 端口运行，就变成了「必须先起服务」
    的两步操作，CI 里也不方便。这里直接 import app 拿到 spec 写文件，
    让类型生成只依赖后端源码。

用法：
    cd backend && uv run python scripts/dump_openapi.py
    # 或指定输出路径
    uv run python scripts/dump_openapi.py ../frontend/openapi.json
"""

import json
import sys
from pathlib import Path

# 允许直接以脚本方式运行（scripts/ 不在包内，需要把 backend/ 加进 sys.path）
BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.main import app  # noqa: E402

DEFAULT_OUTPUT = BACKEND_ROOT.parent / "frontend" / "openapi.json"


def main() -> int:
    output = Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else DEFAULT_OUTPUT

    spec = app.openapi()
    output.parent.mkdir(parents=True, exist_ok=True)
    # 末尾补一个换行，避免 prettier / git 报 "no newline at end of file"
    output.write_text(
        json.dumps(spec, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    paths = spec.get("paths", {})
    schemas = spec.get("components", {}).get("schemas", {})
    print(f"OpenAPI 已导出: {output}")
    print(f"  路径 {len(paths)} 个, schema {len(schemas)} 个")
    for p in sorted(paths):
        methods = ",".join(sorted(m.upper() for m in paths[p]))
        print(f"    {methods:12s} {p}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
