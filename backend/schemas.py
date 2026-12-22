from typing import Literal

from pydantic import BaseModel, Field, field_validator

Decision = Literal["approve", "partial", "reject", "query"]


class EvalClaimRequest(BaseModel):
    claim_id: str = Field(min_length=1, max_length=80)
    policy_number: str = Field(min_length=1, max_length=80)
    files: list[str] = Field(min_length=1, max_length=30)
    network: bool = True

    @field_validator("claim_id")
    @classmethod
    def safe_claim_id(cls, value: str) -> str:
        import re

        if not re.fullmatch(r"[A-Za-z0-9_-]+", value):
            raise ValueError("claim_id may contain letters, numbers, underscores and hyphens only")
        return value


class OverrideRequest(BaseModel):
    decision: Decision
    payable_amount: int = Field(ge=0, le=100_000_000)
    reason: str = Field(min_length=10, max_length=1_000)
    officer: str = Field(min_length=2, max_length=120)


class UploadedFile(BaseModel):
    upload_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    file_name: str = Field(min_length=1, max_length=300)
    content_type: str = Field(default="application/octet-stream", max_length=100)


class UploadClaimRequest(BaseModel):
    policy_number: str = Field(min_length=1, max_length=80)
    claim_id: str = Field(default="", max_length=80)
    network: bool = True
    files: list[UploadedFile] = Field(min_length=1, max_length=40)


class CoreSubmitRequest(BaseModel):
    officer: str = Field(min_length=2, max_length=120)
    remarks: str = Field(default="Reviewed in Starr Claims Copilot", max_length=1_500)


class ChatRequest(BaseModel):
    question: str = Field(min_length=3, max_length=1_000)
