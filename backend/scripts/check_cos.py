"""检查 COS 配置并验证连通性。

用法：
    cd backend && uv run python scripts/check_cos.py

会依次检查：配置是否完整 -> 客户端能否构造 -> 桶是否可达，
并打印出当前配置来自哪个文件，便于排查「改了没生效」。
"""

import asyncio
import sys
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from app.core.config import _find_env_file, _find_local_yaml, settings  # noqa: E402
from app.core.exceptions import ConfigurationError  # noqa: E402
from app.storage.cos_client import CosClient  # noqa: E402


def mask(value: str) -> str:
    """密钥只显示前 6 位，避免日志泄漏。"""
    if not value:
        return "(空)"
    return f"{value[:6]}...({len(value)} 字符)"


async def main() -> int:
    print("配置文件查找结果:")
    print(f"  .env                  -> {_find_env_file()}")
    print(f"  application-local.yml -> {_find_local_yaml()}")
    print()
    print("当前生效配置（application-local.yml 优先于 .env）:")
    print(f"  COS_SECRET_ID  = {mask(settings.cos_secret_id)}")
    print(f"  COS_SECRET_KEY = {mask(settings.cos_secret_key)}")
    print(f"  COS_BUCKET     = {settings.cos_bucket or '(空)'}")
    print(f"  COS_REGION     = {settings.cos_region}")
    print()

    missing = [
        name
        for name, ok in (
            ("COS_SECRET_ID", bool(settings.cos_secret_id)),
            ("COS_SECRET_KEY", bool(settings.cos_secret_key)),
            ("COS_BUCKET", bool(settings.cos_bucket)),
        )
        if not ok
    ]
    if missing:
        print(f"[未通过] 缺少配置: {', '.join(missing)}")
        print()
        print("请编辑项目根目录的 application-local.yml（不入库）填写，")
        print("或写入 .env。改完记得重启后端，settings 是启动时缓存的。")
        return 1

    print("[通过] 三项必填配置齐全")
    print()

    try:
        client = CosClient()
    except ConfigurationError as exc:
        print(f"[未通过] 客户端构造失败: {exc.message}")
        return 1
    print("[通过] CosClient 构造成功")
    print(f"  bucket = {client.bucket}")
    print(f"  region = {client.region}")
    print()

    print("正在探测桶可达性（head_bucket）...")
    try:
        ok = await client.ping()
    except Exception as exc:
        print(f"[未通过] 探测异常: {type(exc).__name__}: {exc}")
        return 1

    if ok:
        print("[通过] 桶可达，凭据有效")
        print()
        print("可以启动了:")
        print("  cd backend && uv run uvicorn app.main:app --reload --port 8000")
        return 0

    print("[未通过] 桶不可达 —— 常见原因:")
    print("  1. SecretId / SecretKey 填错或已被禁用")
    print("  2. Bucket 名称缺少 APPID 后缀（应为 mybucket-1250000000 形式）")
    print("  3. Region 与桶实际所在地域不一致")
    print("  4. 该密钥没有对应桶的访问权限")
    return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
