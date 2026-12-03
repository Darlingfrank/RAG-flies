"""跨资源共用的类型。"""

from typing import Annotated, Literal

from fastapi import Query

# 与 app.db.models.DocumentStatus 同步。
# 用 Literal 而不是裸 str 或枚举：
#   - 裸 str 会让前端的 gen:api 产出 status: string，丢掉字面量保护
#   - 枚举会生成独立的 $ref，前端需要额外 import
#   - Literal 直接内联成 'uploading' | 'parsing' | ... 的联合类型
DocumentStatusValue = Literal[
    "uploading",
    "parsing",
    "indexing",
    "ready",
    "failed",
]

PageQuery = Annotated[int, Query(ge=1, description="页码，从 1 开始")]
PageSizeQuery = Annotated[int, Query(ge=1, le=100, description="每页条数")]
