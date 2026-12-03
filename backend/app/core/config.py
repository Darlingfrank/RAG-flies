"""Application settings, loaded from environment variables and `.env`.

Uses pydantic-settings. The .env file is looked up automatically by walking
upwards from this file, so the process working directory does not matter
(pydantic-settings resolves a relative env_file against the cwd).

除了 .env，还支持一个**不入库的本地覆盖文件** application-local.yml：

    优先级（高 -> 低）: 环境变量 > application-local.yml > .env > 字段默认值

这样 .env 可以放可提交的样板值，而真实密钥写在 application-local.yml
（已在 .gitignore 中忽略），两者都不提交也不会互相干扰。
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import (
    BaseSettings,
    PydanticBaseSettingsSource,
    SettingsConfigDict,
    YamlConfigSettingsSource,
)

# 本地覆盖文件名。放在项目根目录（与 .env 同级）。
LOCAL_YAML_NAME = "application-local.yml"


def _find_env_file() -> Path | None:
    """Walk up from this file and return the first .env found, or None."""
    for parent in Path(__file__).resolve().parents:
        candidate = parent / ".env"
        if candidate.is_file():
            return candidate
    return None


def _find_local_yaml() -> Path | None:
    """向上查找 application-local.yml，找不到返回 None。

    注意必须判断 is_file()：YamlConfigSettingsSource 拿到一个不存在的路径会报错，
    而这个文件是可选的（用户没创建时应该静默跳过）。
    """
    for parent in Path(__file__).resolve().parents:
        candidate = parent / LOCAL_YAML_NAME
        if candidate.is_file():
            return candidate
    return None


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_find_env_file() or ".env",
        env_file_encoding="utf-8",
        # 传给 YamlConfigSettingsSource 的默认路径；None 表示跳过该源
        yaml_file=_find_local_yaml(),
        yaml_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    # --- application ---
    app_name: str = "rag-knowledge-base"
    log_level: str = "INFO"

    # --- postgres ---
    postgres_user: str = "rag"
    postgres_password: str = "rag"
    postgres_db: str = "rag_kb"
    postgres_port: int = 5432
    database_url: str = "postgresql+asyncpg://rag:rag@localhost:5432/rag_kb"

    # --- tencent cloud cos (object storage) ---
    # Maps to the COS_SECRET_ID / COS_SECRET_KEY / COS_REGION / COS_BUCKET
    # entries in .env.
    cos_secret_id: str = Field(default="", alias="COS_SECRET_ID")
    cos_secret_key: str = Field(default="", alias="COS_SECRET_KEY")
    cos_region: str = Field(default="ap-guangzhou", alias="COS_REGION")
    cos_bucket: str = Field(default="", alias="COS_BUCKET")

    # --- cors ---
    cors_origins: str = Field(
        default="http://localhost:5173",
        alias="CORS_ORIGINS",
    )

    # --- embedding (DashScope OpenAI-compatible endpoint) ---
    embedding_api_key: str = Field(default="", alias="EMBEDDING_API_KEY")
    embedding_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        alias="EMBEDDING_BASE_URL",
    )
    embedding_model: str = Field(default="text-embedding-v3", alias="EMBEDDING_MODEL")
    # Dimension must stay in sync with vector(N) in the model and the alembic
    # migration. Changing it requires rebuilding the table.
    embedding_dim: int = Field(default=1024, alias="EMBEDDING_DIM")
    embedding_batch_size: int = Field(default=10, alias="EMBEDDING_BATCH_SIZE")

    # --- document upload and chunking ---
    upload_max_size_mb: int = Field(default=50, alias="UPLOAD_MAX_SIZE_MB")
    chunk_size: int = Field(default=600, alias="CHUNK_SIZE")
    chunk_overlap: int = Field(default=60, alias="CHUNK_OVERLAP")

    # --- chat 模型（DashScope OpenAI 兼容协议） ---
    # 默认与 embedding 同 base_url
    chat_api_key: str = Field(default="", alias="CHAT_API_KEY")
    chat_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-mode/v1",
        alias="CHAT_BASE_URL",
    )
    chat_model: str = Field(default="qwen-plus", alias="CHAT_MODEL")

    # --- 检索与问答 ---
    # 检索 Top-K：交给 LLM 的候选 chunk 数量
    retrieval_top_k: int = Field(default=5, alias="RETRIEVAL_TOP_K")
    # 拒答阈值：cosine similarity (= 1 - cosine_distance) 的下限。
    # Top-K 中最高分仍低于此值就直接拒答，不调 LLM。
    retrieval_min_score: float = Field(default=0.6, alias="RETRIEVAL_MIN_SCORE")
    # 多轮窗口：load_context 节点取最近多少轮塞进 prompt
    chat_history_window: int = Field(default=5, alias="CHAT_HISTORY_WINDOW")
    # RRF 融合常数 k：score = Σ 1/(k + rank)。越小越偏向高排名条目
    rrf_k: int = Field(default=60, alias="RRF_K")
    # 单路召回条数（两路各取这么多，RRF 融合后截到 retrieval_top_k）
    retrieval_recall_top_k: int = Field(default=20)
    # 查询优化总开关。关闭时 route_query 直接返回 original，零额外 LLM 调用
    query_route_enabled: bool = Field(
        default=False, alias="QUERY_ROUTE_ENABLED"
    )
    # multi_query 策略生成几条子查询（每条都要 embedding + 检索，成本线性上升）
    multi_query_count: int = Field(default=3, alias="MULTI_QUERY_COUNT")

    # --- Agentic RAG（第 7 章）---
    # 关掉后图退化为单轮检索，作为「单轮 vs agent 循环」的对比开关
    agent_loop_enabled: bool = Field(default=True, alias="AGENT_LOOP_ENABLED")
    # 最大检索轮次（含首轮）。LLM 决策最多触发 max_rounds-1 次再检索
    agent_max_rounds: int = Field(default=3, alias="AGENT_MAX_ROUNDS")

    # ===== Reranker（DashScope qwen3-rerank，第 8 章）=====
    # 关掉后 rerank 节点直接透传，作为有/无精排的对比开关
    rerank_enabled: bool = Field(default=True, alias="RERANK_ENABLED")
    # DashScope rerank 端点，不是标准 OpenAI API
    rerank_base_url: str = Field(
        default="https://dashscope.aliyuncs.com/compatible-api/v1/reranks",
        alias="RERANK_BASE_URL",
    )
    rerank_model: str = Field(default="qwen3-rerank", alias="RERANK_MODEL")
    # 留空时复用 chat_api_key（同一份 DashScope key，避免重复配置）
    rerank_api_key: str = Field(default="", alias="RERANK_API_KEY")
    # rerank Top1 相关度阈值；低于此值视为「上下文不足」由 judge_context 触发拒答
    # qwen3-rerank 输出 relevance_score ∈ [0, 1]，0.3 是经验值
    rerank_min_score: float = Field(default=0.3, alias="RERANK_MIN_SCORE")
    # 请求超时（秒），rerank 是同步调用主链路，超时要短一点避免拖慢回答
    rerank_timeout: float = Field(default=8.0, alias="RERANK_TIMEOUT")

    # ===== 答案校验（第 8 章）=====
    # 关掉后跳过 verify_answer 调用，方便对比有/无引用支撑校验的效果
    verify_answer_enabled: bool = Field(
        default=True, alias="VERIFY_ANSWER_ENABLED"
    )

    # ===== Redis（语义缓存 / 限流 / Celery broker，第 12 章引入）=====
    # 应用直接客户端，不同 db 索引让 Celery broker / backend 互不干扰
    redis_url: str = Field(default="redis://localhost:6379/0", alias="REDIS_URL")
    celery_broker_url: str = Field(
        default="redis://localhost:6379/1", alias="CELERY_BROKER_URL"
    )
    celery_result_backend: str = Field(
        default="redis://localhost:6379/2", alias="CELERY_RESULT_BACKEND"
    )

    # ===== 语义缓存（第 12 章）=====
    semantic_cache_enabled: bool = Field(default=True, alias="SEMANTIC_CACHE_ENABLED")
    semantic_cache_ttl_seconds: int = Field(
        default=3600, alias="SEMANTIC_CACHE_TTL_SECONDS"
    )
    # RediSearch 内部用「余弦距离 = 1 - 余弦相似度」做 KNN 查询，转换在 service 层完成
    semantic_cache_min_similarity: float = Field(
        default=0.92, alias="SEMANTIC_CACHE_MIN_SIMILARITY"
    )

    # ===== 滑动窗口限流（第 12 章）=====
    rate_limit_enabled: bool = Field(default=True, alias="RATE_LIMIT_ENABLED")
    rate_limit_per_minute: int = Field(default=60, alias="RATE_LIMIT_PER_MINUTE")

    # ===== 认证 =====
    # JWT 签名密钥；为空时启动期打 ERROR 警告但不阻断（教学场景，避免学员忘配跑不起来）
    # 生产部署务必改成足够长的随机串
    jwt_secret: str = Field(default="", alias="JWT_SECRET")
    jwt_algorithm: str = Field(default="HS256", alias="JWT_ALGORITHM")
    # token 默认 24 小时过期
    jwt_expire_minutes: int = Field(default=1440, alias="JWT_EXPIRE_MINUTES")

    # 首次启动种子管理员账号；库内已有用户时跳过
    default_admin_username: str = Field(default="admin", alias="DEFAULT_ADMIN_USERNAME")
    default_admin_password: str = Field(default="admin", alias="DEFAULT_ADMIN_PASSWORD")
    default_admin_display_name: str = Field(
        default="管理员", alias="DEFAULT_ADMIN_DISPLAY_NAME"
    )

    # ===== LangSmith 可观测性 =====
    # 关掉后 @traceable / LangChain auto trace 全部降级为 no-op，trace_id 返回 None
    # 开发期不填 LangSmith key 不影响项目正常跑
    langsmith_tracing: bool = Field(default=False, alias="LANGSMITH_TRACING")
    langsmith_api_key: str = Field(default="", alias="LANGSMITH_API_KEY")
    langsmith_project: str = Field(
        default="rag-knowledge-base", alias="LANGSMITH_PROJECT"
    )
    langsmith_endpoint: str = Field(
        default="https://api.smith.langchain.com", alias="LANGSMITH_ENDPOINT"
    )
    # LangSmith UI 私有 URL 前缀，形如 https://smith.langchain.com/o/{org}/projects/p/{project}
    # 包含 workspace/org 信息所以是私有的，配置后才下发跳转链接给前端
    langsmith_run_url_prefix: str = Field(
        default="", alias="LANGSMITH_RUN_URL_PREFIX"
    )

    @property
    def observability_enabled(self) -> bool:
        """LangSmith 实际生效条件: 开关打开 + key 已配置。任一缺失都视为关闭。"""
        return bool(self.langsmith_tracing and self.langsmith_api_key)

    @property
    def effective_rerank_api_key(self) -> str:
        """rerank_api_key 留空时回落到 chat_api_key，二者本来就是同一份 DashScope key。"""
        return self.rerank_api_key or self.chat_api_key

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        """决定各配置源的优先级（靠前的优先）。"""
        sources: list[PydanticBaseSettingsSource] = [
            init_settings,  # 显式传参最高
            env_settings,  # 真实环境变量次之
        ]
        # 只有在文件存在时才挂 YAML 源，否则 pydantic-settings 会因为
        # 路径不存在而报错
        if cls.model_config.get("yaml_file"):
            sources.append(YamlConfigSettingsSource(settings_cls))
        # .env 作为兜底样板值
        sources.append(dotenv_settings)
        sources.append(file_secret_settings)
        return tuple(sources)

    @property
    def cos_configured(self) -> bool:
        """True when the three required COS values are all present."""
        return bool(self.cos_secret_id and self.cos_secret_key and self.cos_bucket)

    @property
    def cors_origins_list(self) -> list[str]:
        """Comma-separated origins as a list, blanks removed."""
        return [o.strip() for o in self.cors_origins.split(",") if o.strip()]

    @property
    def embedding_configured(self) -> bool:
        """True when an embedding API key has been provided."""
        return bool(self.embedding_api_key)

    @property
    def chat_configured(self) -> bool:
        """True when a chat API key has been provided."""
        return bool(self.chat_api_key)

    @property
    def upload_max_size_bytes(self) -> int:
        """Upload limit in bytes, for request-size checks."""
        return self.upload_max_size_mb * 1024 * 1024


@lru_cache
def get_settings() -> Settings:
    """Return the single cached Settings instance."""
    return Settings()


# Module-level instance, so both styles work:
#   from app.core.config import settings       (tutorial style)
#   from app.core.config import get_settings   (function style)
settings: Settings = get_settings()
