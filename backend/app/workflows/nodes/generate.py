"""stream_generate：流式生成答案。

与其它节点不同，它返回 AsyncIterator[str] 而不是 dict ——
流式 token 是逐步产生的，按「节点返回 dict」的范式没法多次 yield。
调用方拿到这个迭代器后，一边 yield SSE token，一边把所有 delta
拼起来写回 state["answer"]。
"""

from collections.abc import AsyncIterator

from app.llm.models import get_chat_model
from app.llm.prompts import build_answer_messages
from app.workflows.rag_state import RAGState


async def stream_generate(state: RAGState) -> AsyncIterator[str]:
    messages = build_answer_messages(
        question=state["question"],
        chunks=state["retrieved_chunks"],
        # 历史既可能来自 load_context，也可能调用方直接塞进 state；
        # get 兜底避免 KeyError。
        history=state.get("chat_history", []),
    )
    async for chunk in get_chat_model().astream(messages):
        text = chunk.content
        if not text:
            continue
        # langchain 的 content 类型是 str | list[str | dict]。
        # 纯文本模型理论上一路走 str 分支，list 分支兜底是为了过类型检查，
        # 也兼容将来换成多模态模型的情况。
        if isinstance(text, str):
            yield text
        else:
            yield "".join(
                part.get("text", "")
                for part in text
                if isinstance(part, dict)
            )
