"""答案可信度校验器。

verify 是加分项而非闸门：任何异常一律降级 verified=True。
模型抖动时宁愿放过疑似不支撑的答案，也不能因为校验器自己挂掉
就把所有问答都强制覆盖成拒答。
"""

import json
from dataclasses import dataclass

from app.core.logging import get_logger
from app.llm.models import get_chat_model
from app.llm.prompts import build_verify_answer_messages, format_context
from app.llm.query_rewriter import _extract_text
from app.retrieval.vector_retriever import RetrievedChunk

logger = get_logger(__name__)


@dataclass(frozen=True)
class VerifyResult:
    """answer_verifier 单次校验结果。

    verified=True 时 reason 可能是空字符串（不需要解释为什么通过）。
    """

    verified: bool
    reason: str


class AnswerVerifier:
    """LLM 答案可信度校验器。"""

    async def verify(
        self,
        question: str,
        answer: str,
        chunks: list[RetrievedChunk],
    ) -> VerifyResult:
        # 没有引用候选时不做校验: 要么是拒答场景（service 已经标 refused），
        # 要么是异常路径，校验也没有参考片段可对照
        if not chunks or not answer.strip():
            return VerifyResult(verified=True, reason="")

        messages = build_verify_answer_messages(
            question=question,
            answer=answer,
            chunks_text=format_context(chunks),
        )
        try:
            response = await get_chat_model().ainvoke(messages)
            raw = _extract_text(response.content).strip()
            return _parse_result(raw)
        except Exception:
            logger.exception(
                "answer verifier 调用失败，降级 verified=True: question=%r", question
            )
            return VerifyResult(verified=True, reason="verifier_exception")


_verifier: AnswerVerifier | None = None


def get_answer_verifier() -> AnswerVerifier:
    global _verifier
    if _verifier is None:
        _verifier = AnswerVerifier()
    return _verifier


def _parse_result(raw: str) -> VerifyResult:
    """解析 LLM JSON 输出。任何字段非法 -> 降级 verified=True。"""
    text = raw.strip()
    # 容错: 模型偶尔会把 JSON 包在 ```json ... ``` 里
    if text.startswith("```"):
        text = text.strip("`")
        if text.lower().startswith("json"):
            text = text[4:]
        text = text.strip()

    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        logger.warning("answer verifier JSON 解析失败，降级 verified=True: raw=%r", raw)
        return VerifyResult(verified=True, reason="verifier_parse_failed")

    if not isinstance(data, dict):
        return VerifyResult(verified=True, reason="verifier_parse_failed")

    verified_raw = data.get("verified")
    # 严格只认布尔值；字符串 "true" / 1 等都视为非法，避免歧义
    if not isinstance(verified_raw, bool):
        logger.warning(
            "answer verifier 返回 verified 字段非布尔，降级 verified=True: raw=%r", raw
        )
        return VerifyResult(verified=True, reason="verifier_invalid_verified")

    reason = str(data.get("reason") or "").strip()
    return VerifyResult(verified=verified_raw, reason=reason)
