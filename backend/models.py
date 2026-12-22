from sqlalchemy import (
    BigInteger,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    LargeBinary,
    String,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.mysql import MEDIUMTEXT
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .db import Base

LongText = Text().with_variant(MEDIUMTEXT(), "mysql")


class Claim(Base):
    __tablename__ = "claims"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    claim_id: Mapped[str] = mapped_column("claim_id", String(80), unique=True)
    policy_number: Mapped[str] = mapped_column("policy_number", String(80))
    status: Mapped[str] = mapped_column(String(20), default="queued")
    progress: Mapped[int] = mapped_column(Integer, default=0)
    stage: Mapped[str] = mapped_column(String(100), default="Queued")
    decision: Mapped[str | None] = mapped_column(String(20), nullable=True)
    payable_amount: Mapped[int | None] = mapped_column("payable_amount", Integer, nullable=True)
    fields_json: Mapped[str | None] = mapped_column("fields_json", Text, nullable=True)
    result_json: Mapped[str | None] = mapped_column("result_json", LongText, nullable=True)
    source_files_json: Mapped[str] = mapped_column("source_files_json", Text)
    policy_json: Mapped[str | None] = mapped_column("policy_json", Text, nullable=True)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_demo: Mapped[int] = mapped_column("is_demo", Integer, default=0)
    processing_ms: Mapped[int | None] = mapped_column("processing_ms", Integer, nullable=True)
    cost_paise: Mapped[int] = mapped_column("cost_paise", Integer, default=0)
    processing_started_at: Mapped[object | None] = mapped_column("processing_started_at", DateTime, nullable=True)
    completed_at: Mapped[object | None] = mapped_column("completed_at", DateTime, nullable=True)
    attempts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    lease_token: Mapped[str | None] = mapped_column(String(40), nullable=True)
    lease_until: Mapped[object | None] = mapped_column(DateTime, nullable=True)
    decided_by: Mapped[str | None] = mapped_column(String(120), nullable=True)
    decided_at: Mapped[object | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[object] = mapped_column("created_at", DateTime, server_default=func.now())
    updated_at: Mapped[object] = mapped_column("updated_at", DateTime, server_default=func.now(), onupdate=func.now())

    documents = relationship("Document", back_populates="claim", cascade="all, delete-orphan")
    audit_events = relationship("AuditEvent", back_populates="claim")
    core_submissions = relationship("CoreSubmission", back_populates="claim")

    __table_args__ = (Index("claims_status_idx", "status"), Index("claims_created_idx", "created_at"))


class Document(Base):
    __tablename__ = "documents"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    claim_pk: Mapped[int] = mapped_column("claim_id", BigInteger, ForeignKey("claims.id"))
    file_name: Mapped[str] = mapped_column("file_name", String(512))
    source_url: Mapped[str | None] = mapped_column("source_url", Text, nullable=True)
    storage_key: Mapped[str | None] = mapped_column("storage_key", Text, nullable=True)
    content_type: Mapped[str] = mapped_column("content_type", String(120))
    sha256: Mapped[str] = mapped_column(String(64))
    document_type: Mapped[str] = mapped_column("document_type", String(30))
    page_number: Mapped[int] = mapped_column("page_number", Integer, default=1)
    extracted_text: Mapped[str] = mapped_column("extracted_text", LongText)
    confidence: Mapped[int] = mapped_column(Integer, default=0)
    provider: Mapped[str] = mapped_column(String(60))
    rows_json: Mapped[str | None] = mapped_column(LongText, nullable=True)
    created_at: Mapped[object] = mapped_column("created_at", DateTime, server_default=func.now())

    claim = relationship("Claim", back_populates="documents")
    __table_args__ = (Index("documents_claim_idx", "claim_id"), Index("documents_hash_idx", "sha256"))


class AuditEvent(Base):
    __tablename__ = "audit_events"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    claim_pk: Mapped[int] = mapped_column("claim_id", BigInteger, ForeignKey("claims.id"))
    actor: Mapped[str] = mapped_column(String(120))
    action: Mapped[str] = mapped_column(String(120))
    reason: Mapped[str] = mapped_column(Text)
    payload_json: Mapped[str] = mapped_column("payload_json", Text)
    occurred_at: Mapped[str | None] = mapped_column(String(40), nullable=True)
    prev_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    event_hash: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[object] = mapped_column("created_at", DateTime, server_default=func.now())

    claim = relationship("Claim", back_populates="audit_events")
    __table_args__ = (Index("audit_claim_idx", "claim_id"),)


class CoreSubmission(Base):
    __tablename__ = "core_submissions"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    claim_pk: Mapped[int] = mapped_column("claim_id", BigInteger, ForeignKey("claims.id"))
    request_id: Mapped[str] = mapped_column("request_id", String(120))
    reference_number: Mapped[str | None] = mapped_column("reference_number", String(120), nullable=True)
    status: Mapped[str] = mapped_column(String(80))
    response_json: Mapped[str] = mapped_column("response_json", Text)
    created_at: Mapped[object] = mapped_column("created_at", DateTime, server_default=func.now())
    updated_at: Mapped[object] = mapped_column("updated_at", DateTime, server_default=func.now(), onupdate=func.now())

    claim = relationship("Claim", back_populates="core_submissions")
    __table_args__ = (UniqueConstraint("request_id", name="core_request_idx"), Index("core_claim_idx", "claim_id"))


class FileChunk(Base):
    """Original documents, stored in the same India-region database so any instance can process or show them."""

    __tablename__ = "file_chunks"
    file_key: Mapped[str] = mapped_column(String(80), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    data: Mapped[bytes] = mapped_column(LargeBinary(length=2**24 - 1))
    created_at: Mapped[object] = mapped_column(DateTime, server_default=func.now())


class BillFingerprint(Base):
    """What makes a bill recognisable on another claim: its file, its number, or its patient, stay and amount."""

    __tablename__ = "bill_fingerprints"
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, "sqlite"), primary_key=True, autoincrement=True)
    claim_pk: Mapped[int] = mapped_column("claim_id", BigInteger, ForeignKey("claims.id"))
    kind: Mapped[str] = mapped_column(String(20))
    value: Mapped[str] = mapped_column(String(80))
    __table_args__ = (Index("fingerprint_value_idx", "value", "kind"), Index("fingerprint_claim_idx", "claim_id"))
