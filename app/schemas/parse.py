from pydantic import BaseModel, Field

from app.schemas.common import ParseResult


class ParseRequest(BaseModel):
    source: str = Field(..., min_length=1)


class ParseResponse(BaseModel):
    success: bool = True
    data: ParseResult
