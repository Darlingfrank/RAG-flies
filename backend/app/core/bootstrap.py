"""把 .env 里少数「第三方库要通过 os.environ 读取」的变量注入进程环境。

背景
----
pydantic-settings 只把 .env 解析进 Settings 对象，不会写 os.environ。
而 HuggingFace 系库（docling 依赖）是在**导入时**读环境变量：

    # huggingface_hub/constants.py
    ENDPOINT = os.getenv("HF_ENDPOINT", _HF_DEFAULT_ENDPOINT).rstrip("/")

所以只在 .env 里写 HF_ENDPOINT 是无效的，必须在导入这些库之前注入。

为什么用白名单而不是 load_dotenv(override=True)
------------------------------------------------
全量覆盖会破坏 pydantic-settings 的既定优先级：
环境变量本应覆盖 .env（方便容器/CI 临时覆写），
一旦把 .env 的值写回 os.environ，运行时覆写就失效了。
这里只桥接第三方库真正需要的少数变量，其余仍由 pydantic-settings 管理。
"""

import os
from pathlib import Path

from dotenv import dotenv_values

# 需要桥接到 os.environ 的变量白名单。
# 这些都不是本项目 Settings 的字段，而是第三方库读取的约定变量。
BRIDGE_KEYS = frozenset(
    {
        "HF_ENDPOINT",  # HuggingFace 镜像站
        "HF_HOME",  # HF 缓存目录
        "HF_HUB_OFFLINE",  # 离线模式
        "HF_HUB_DISABLE_TELEMETRY",  # 关闭遥测
        "TRANSFORMERS_OFFLINE",
    }
)


def env_file_path() -> Path | None:
    """从本文件向上查找第一个 .env。"""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".env"
        if candidate.is_file():
            return candidate
    return None


def bridge_env() -> list[str]:
    """把白名单内的变量从 .env 注入 os.environ。

    已存在的环境变量不覆盖（保留容器/CI 的运行时覆写能力）。
    返回本次实际注入的键名，便于启动日志确认。
    """
    path = env_file_path()
    if path is None:
        return []

    injected: list[str] = []
    for key, value in dotenv_values(path).items():
        if key in BRIDGE_KEYS and value and key not in os.environ:
            os.environ[key] = value
            injected.append(key)
    return injected
