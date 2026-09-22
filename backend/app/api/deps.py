from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import get_session

DepSession = Annotated[AsyncSession, Depends(get_session)]

# Alias: the tutorial imports DbSession, keep both names valid.
DbSession = DepSession
