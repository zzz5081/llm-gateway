from datetime import datetime
from pydantic import BaseModel,Field
class DocumentIn(BaseModel):
    title: str = Field(min_length=1 ,max_length=200)
    content: str 

class DocumentOut(BaseModel):
    doc_id: int
    chunks: int

class DocumentItem(BaseModel):
    id: int
    title: str
    chunk_count: int
    created_at: datetime

class AskIn(BaseModel):
    question: str
    top_k: int = Field(default=3, ge=1,le=10)

class SourceOut(BaseModel):
    doc_title: str
    chunk_idx: int
    score: float
    text_snippet: str

class AskOut(BaseModel):
    answer: str
    sources: list[SourceOut]    