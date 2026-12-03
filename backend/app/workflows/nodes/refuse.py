"""refuse：统一输出拒答文案。

把「拒绝回答」收敛成一个专门节点，避免拒答文案散落在多个节点里。
"""

from app.llm.prompts import REFUSAL_ANSWER
from app.workflows.rag_state import RAGState


async def refuse(state: RAGState) -> RAGState:
    return {"refused": True, "answer": REFUSAL_ANSWER}
