import hashlib
import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import and_, delete, desc, or_, select
from sqlalchemy.orm import Session

from .models import AuditEvent, BillFingerprint, Claim, CoreSubmission, Document
from .services.types import ClaimFile


def parse_json(value: str | None, fallback: Any) -> Any:
    if not value:
        return fallback
    try:
        return json.loads(value)
    except (TypeError, json.JSONDecodeError):
        return fallback


def find_claim_by_id(session: Session, claim_pk: int) -> Claim | None:
    return session.get(Claim, claim_pk)


def find_claim_by_claim_id(session: Session, claim_id: str) -> Claim | None:
    return session.scalar(select(Claim).where(Claim.claim_id == claim_id))


def source_payload(files: list[ClaimFile], network: bool) -> dict[str, Any]:
    return {
        "files": [
            {"fileName": file.file_name, "sourceUrl": file.source_url, "storageKey": file.storage_key, "contentType": file.content_type}
            for file in files
        ],
        "network": network,
    }


def create_claim(
    session: Session, claim_id: str, policy_number: str, files: list[ClaimFile], network: bool, is_demo: bool = False
) -> Claim:
    claim = Claim(
        claim_id=claim_id,
        policy_number=policy_number,
        source_files_json=json.dumps(source_payload(files, network)),
        is_demo=1 if is_demo else 0,
        status="queued",
        progress=0,
        attempts=0,
    )
    session.add(claim)
    session.flush()
    record_audit(
        session,
        claim.id,
        "system",
        "claim.queued",
        "Claim accepted for asynchronous processing",
        {"fileCount": len(files), "network": network},
    )
    session.commit()
    return claim


GENESIS = "0" * 64


def audit_hash(previous: str, claim_pk: int, actor: str, action: str, reason: str, payload_json: str, occurred_at: str) -> str:
    body = json.dumps([previous, claim_pk, actor, action, reason, payload_json, occurred_at], ensure_ascii=False)
    return hashlib.sha256(body.encode()).hexdigest()


def record_audit(session: Session, claim_pk: int, actor: str, action: str, reason: str, payload: dict[str, Any] | None = None) -> None:
    """Append an event whose hash covers the one before it, so an edited or deleted event is detectable."""
    session.flush()
    previous = (
        session.scalar(select(AuditEvent.event_hash).where(AuditEvent.claim_pk == claim_pk).order_by(desc(AuditEvent.id)).limit(1))
        or GENESIS
    )
    payload_json, occurred_at = json.dumps(payload or {}), datetime.now(UTC).isoformat()
    session.add(
        AuditEvent(
            claim_pk=claim_pk,
            actor=actor,
            action=action,
            reason=reason,
            payload_json=payload_json,
            occurred_at=occurred_at,
            prev_hash=previous,
            event_hash=audit_hash(previous, claim_pk, actor, action, reason, payload_json, occurred_at),
        )
    )
    session.flush()


def verify_audit(events: list[AuditEvent]) -> bool:
    """Check the chain. `events` must be every event of one claim, oldest first."""
    previous = GENESIS
    for event in events:
        if event.event_hash is None:  # written before the chain was introduced
            continue
        expected = audit_hash(
            previous, event.claim_pk, event.actor, event.action, event.reason, event.payload_json, event.occurred_at or ""
        )
        if event.prev_hash != previous or event.event_hash != expected:
            return False
        previous = event.event_hash
    return True


def list_claims(session: Session) -> list[Claim]:
    return list(session.scalars(select(Claim).order_by(desc(Claim.id)).limit(500)))


def list_documents(session: Session, claim_pk: int) -> list[Document]:
    return list(session.scalars(select(Document).where(Document.claim_pk == claim_pk).order_by(Document.id)))


def list_audit(session: Session, claim_pk: int) -> list[AuditEvent]:
    """Every event of a claim, oldest first."""
    return list(session.scalars(select(AuditEvent).where(AuditEvent.claim_pk == claim_pk).order_by(AuditEvent.id)))


def latest_core_submission(session: Session, claim_pk: int) -> CoreSubmission | None:
    return session.scalar(select(CoreSubmission).where(CoreSubmission.claim_pk == claim_pk).order_by(desc(CoreSubmission.id)).limit(1))


def save_fingerprints(session: Session, claim_pk: int, fingerprints: list[tuple[str, str]]) -> None:
    session.execute(delete(BillFingerprint).where(BillFingerprint.claim_pk == claim_pk))
    session.add_all(BillFingerprint(claim_pk=claim_pk, kind=kind, value=value) for kind, value in fingerprints)


def find_duplicate(session: Session, claim_pk: int, fingerprints: list[tuple[str, str]]) -> str:
    """Claim ID of the earliest claim that already used this bill. Only earlier claims count: the first is the original."""
    if not fingerprints:
        return ""
    own_demo = select(Claim.is_demo).where(Claim.id == claim_pk).scalar_subquery()  # demo claims never count against real ones
    matches = or_(*(and_(BillFingerprint.kind == kind, BillFingerprint.value == value) for kind, value in fingerprints))
    return (
        session.scalar(
            select(Claim.claim_id)
            .join(BillFingerprint, BillFingerprint.claim_pk == Claim.id)
            .where(BillFingerprint.claim_pk < claim_pk, matches, or_(Claim.is_demo == 0, own_demo == 1))
            .order_by(Claim.id)
            .limit(1)
        )
        or ""
    )
