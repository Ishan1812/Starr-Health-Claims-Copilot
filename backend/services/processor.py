"""The claim job: a database-backed queue with leases, retries and progress.

The database row is the queue. A worker takes a claim by writing a lease; if the worker dies, the lease runs out and the
next status poll, dashboard refresh or sweeper takes the claim over. No separate broker is needed for the pilot.
"""

import json
import re
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from typing import Any

from sqlalchemy import and_, or_, select, update

from ..config import get_settings
from ..db import SessionLocal
from ..models import Claim, Document
from ..repository import (
    create_claim,
    find_claim_by_claim_id,
    find_claim_by_id,
    find_duplicate,
    record_audit,
    save_fingerprints,
    source_payload,
)
from .adjudicator import adjudicate
from .core_client import CoreError, get_core_client
from .extraction import document_type_counts, extract_claim, normalize_bill_number
from .foundry import reason_about_clauses, recover_fields
from .ocr import analyze_document, download_document
from .policies import RULES_VERSION
from .storage import get_file, put_file
from .types import ClaimFile, ExtractionOutput, OcrDocument


class LeaseLost(RuntimeError):
    """Another worker took this claim, or it was resubmitted with new files."""


def utcnow() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


def transient(error: Exception) -> bool:
    return not re.search(
        r"\b(400|401|403|404|413)\b|not configured|Private document|Only public|could not be resolved|No readable|is empty|encrypted",
        str(error),
        re.IGNORECASE,
    )


def retryable(operation, attempts: int = 3):
    for attempt in range(attempts):
        try:
            return operation()
        except Exception as error:
            if not transient(error) or attempt == attempts - 1:
                raise
            time.sleep(0.8 * 2**attempt)
    raise RuntimeError("Operation failed")


# --------------------------------------------------------------------------- queue


def enqueue_claim(claim_id: str, policy_number: str, files: list[ClaimFile], network: bool, is_demo: bool = False) -> int | None:
    """Queue a claim and return its primary key, or None when the same request is already done or running.

    Sending the same claim again is safe. Sending it with different files, or after a failure or a rules update,
    processes it afresh and keeps the earlier history in the audit trail.
    """
    session = SessionLocal()
    try:
        payload = json.dumps(source_payload(files, network))
        claim = find_claim_by_claim_id(session, claim_id)
        if claim is None:
            return create_claim(session, claim_id, policy_number, files, network, is_demo).id
        same = claim.source_files_json == payload and claim.policy_number == policy_number
        current = (json.loads(claim.result_json or "{}")).get("rules_version") == RULES_VERSION
        if same and claim.status in {"queued", "processing"}:
            return claim.id if claim.status == "queued" else None
        if same and claim.status == "ready" and current:
            return None
        record_audit(
            session,
            claim.id,
            "system",
            "claim.requeued",
            "Claim was submitted again and will be processed afresh",
            {"previousDecision": claim.decision, "previousAmount": claim.payable_amount, "fileCount": len(files)},
        )
        claim.policy_number, claim.source_files_json = policy_number, payload
        claim.status, claim.progress, claim.stage, claim.error, claim.attempts = "queued", 0, "Queued", None, 0
        claim.lease_token = claim.lease_until = None
        claim.decision = claim.payable_amount = claim.result_json = claim.fields_json = None
        claim.decided_by = claim.decided_at = None
        claim.created_at = utcnow()
        session.commit()
        return claim.id
    finally:
        session.close()


def take_lease(claim_pk: int) -> str:
    """Atomically claim a queued job, or one whose worker stopped responding. Returns '' if someone else has it."""
    session = SessionLocal()
    try:
        token, now = uuid.uuid4().hex, utcnow()
        taken = session.execute(
            update(Claim)
            .where(
                Claim.id == claim_pk,
                or_(
                    Claim.status == "queued", and_(Claim.status == "processing", or_(Claim.lease_until.is_(None), Claim.lease_until < now))
                ),
            )
            .values(
                status="processing",
                stage="Fetching documents",
                progress=5,
                error=None,
                lease_token=token,
                lease_until=now + timedelta(seconds=get_settings().job_lease_seconds),
                attempts=Claim.attempts + 1,
                processing_started_at=now,
            )
            .execution_options(synchronize_session=False)
        )
        session.commit()
        return token if taken.rowcount == 1 else ""
    finally:
        session.close()


def stalled_claims(limit: int = 5) -> list[int]:
    """Jobs nobody is working on: queued for a while, or processing with an expired lease."""
    session = SessionLocal()
    try:
        now = utcnow()
        return list(
            session.scalars(
                select(Claim.id)
                .where(
                    or_(
                        and_(Claim.status == "queued", Claim.updated_at < now - timedelta(seconds=8)),
                        and_(Claim.status == "processing", Claim.lease_until < now),
                    )
                )
                .order_by(Claim.id)
                .limit(limit)
            )
        )
    finally:
        session.close()


def run_stalled() -> int:
    claims = stalled_claims()
    for claim_pk in claims:
        process_claim(claim_pk)
    return len(claims)


# --------------------------------------------------------------------------- pipeline steps


def hydrate_files(claim: Claim) -> list[ClaimFile]:
    items = json.loads(claim.source_files_json or "{}").get("files", [])

    def load(entry: tuple[int, dict[str, Any]]) -> ClaimFile:
        index, item = entry
        if item.get("sourceUrl"):
            return retryable(lambda: download_document(item["sourceUrl"], index))
        session = SessionLocal()
        try:
            data = get_file(session, item.get("storageKey") or "")
        finally:
            session.close()
        if data is None:
            raise RuntimeError(f"No readable copy of {item.get('fileName')} was stored")
        return ClaimFile(item["fileName"], item.get("contentType") or "application/octet-stream", storage_key=item["storageKey"], data=data)

    with ThreadPoolExecutor(max_workers=4) as pool:
        return list(pool.map(load, enumerate(items)))


def policy_from_documents(extraction: ExtractionOutput, policy_number: str) -> dict[str, Any]:
    return {
        "policyNumber": policy_number,
        "plan": extraction.plan_from_id,
        "memberName": "",
        "age": 0,
        "gender": "",
        "dateOfBirth": extraction.date_of_birth,
        "sumInsured": extraction.sum_insured_from_id,
        "firstPolicyStartDate": "",
        "source": "documents",
    }


def bill_fingerprints(extraction: ExtractionOutput, documents: list[OcrDocument]) -> list[tuple[str, str]]:
    """Three independent ways to recognise a bill, so a re-scan or an edited bill number is still caught."""
    prints = [("file", document.sha256) for document in documents if any(page.document_type == "bill" for page in document.pages)]
    number = normalize_bill_number(extraction.bill_number)
    if len(number) >= 6:
        # A short number such as INV00123 can belong to two hospitals, so it counts only together with the hospital's name.
        hospital = "" if len(number) >= 10 else re.sub(r"[^a-z]", "", extraction.hospital.lower())[:20]
        prints.append(("number", f"{hospital}|{number}"[:80] if hospital else number[:80]))
    fields = extraction.fields
    if all(fields.get(key) for key in ("patient_name", "admission_date", "discharge_date", "total_billed")) and extraction.lines:
        lines = ",".join(str(amount) for amount in sorted(line.amount for line in extraction.lines))
        name = re.sub(r"[^a-z]", "", fields["patient_name"].lower())
        content = f"{name}|{fields['admission_date']}|{fields['discharge_date']}|{lines}"
        prints.append(("content", sha256(content.encode()).hexdigest()))
    return list(dict.fromkeys(prints))


def evaluate(
    documents: list[OcrDocument],
    policy_lookup,
    duplicate_lookup,
    network: bool = True,
    now: str | None = None,
    mark=lambda name: None,
) -> tuple[dict[str, Any], ExtractionOutput, list[tuple[str, str]], dict[str, int]]:
    """OCR output to recommendation. The live worker and the evaluation scripts both run exactly this function."""
    unique = list({document.sha256: document for document in reversed(documents)}.values())[::-1]
    extraction = extract_claim(unique)
    usage = recover_fields(unique, extraction)
    mark("extraction")
    policy, review = policy_lookup(extraction)
    mark("policy_lookup")
    if policy.get("memberName") and not extraction.fields.get("patient_name"):
        extraction.warnings.append("The patient name was not readable on any document.")
    prints = bill_fingerprints(extraction, unique)
    result = adjudicate(extraction, policy, duplicate_lookup(prints), now=now, network=network, extra_review=review)
    result["document_types"] = document_type_counts(documents)
    mark("rules_and_fraud")
    return result, extraction, prints, usage


# --------------------------------------------------------------------------- worker


@contextmanager
def heartbeat(claim_pk: int, token: str):
    """Renew the lease while this worker lives. If the host freezes it, renewal stops and another worker takes over."""
    seconds, done = get_settings().job_lease_seconds, threading.Event()

    def beat() -> None:
        while not done.wait(seconds / 4):
            try:
                with SessionLocal() as session:
                    session.execute(
                        update(Claim)
                        .where(Claim.id == claim_pk, Claim.lease_token == token, Claim.lease_until > utcnow())
                        .values(lease_until=utcnow() + timedelta(seconds=seconds))
                        .execution_options(synchronize_session=False)
                    )
                    session.commit()
            except Exception:
                continue  # the next beat, or the next saved step, renews it

    thread = threading.Thread(target=beat, daemon=True)
    thread.start()
    try:
        yield
    finally:
        done.set()
        thread.join(timeout=5)


def process_claim(claim_pk: int) -> None:
    settings = get_settings()
    while token := take_lease(claim_pk):
        with heartbeat(claim_pk, token):
            again = _run(claim_pk, token, settings)
        if not again:
            return
        time.sleep(2)


def _run(claim_pk: int, token: str, settings) -> bool:
    """Process one attempt. Returns True when the claim was put back in the queue for another attempt."""
    session = SessionLocal()
    started = step_started = time.monotonic()
    steps: list[dict[str, Any]] = []

    def mark(name: str) -> None:
        nonlocal step_started
        steps.append({"name": name, "durationMs": round((time.monotonic() - step_started) * 1000)})
        step_started = time.monotonic()

    def save(**values: Any) -> None:
        """Write only while we still hold the lease, and extend it."""
        held = session.execute(
            update(Claim)
            .where(Claim.id == claim_pk, Claim.lease_token == token)
            .values(lease_until=utcnow() + timedelta(seconds=settings.job_lease_seconds), **values)
            .execution_options(synchronize_session=False)
        )
        if held.rowcount != 1:
            raise LeaseLost
        session.commit()

    def audit(action: str, reason: str, payload: dict[str, Any] | None = None) -> None:
        record_audit(session, claim_pk, "system", action, reason, payload)
        session.commit()

    try:
        claim = find_claim_by_id(session, claim_pk)
        if claim is None:
            return False
        attempt = claim.attempts
        network = bool(json.loads(claim.source_files_json or "{}").get("network", True))
        audit("processing.started", f"Worker started attempt {attempt}", {"attempt": attempt})
        files = hydrate_files(claim)
        if not files:
            raise RuntimeError("No readable claim files were supplied")
        for file in files:
            file.storage_key = file.storage_key or put_file(session, file.data or b"")
        mark("download")

        save(progress=15, stage=f"Reading {len(files)} document{'s' if len(files) != 1 else ''}")
        analyzed: list[OcrDocument] = []
        with ThreadPoolExecutor(max_workers=max(1, min(settings.ocr_parallelism, len(files)))) as pool:
            for document in pool.map(lambda file: retryable(lambda: analyze_document(file)), files):
                analyzed.append(document)
                save(progress=15 + round(len(analyzed) / len(files) * 45), stage=f"Read and classified {len(analyzed)} of {len(files)}")
        mark("ocr_and_classification")

        session.query(Document).filter(Document.claim_pk == claim_pk).delete(synchronize_session=False)
        for document in analyzed:
            for page in document.pages:
                session.add(
                    Document(
                        claim_pk=claim_pk,
                        file_name=document.file_name,
                        source_url=document.source_url,
                        storage_key=document.storage_key,
                        content_type=document.content_type,
                        sha256=document.sha256,
                        document_type=page.document_type or document.document_type,
                        page_number=page.page_number,
                        extracted_text=page.text,
                        confidence=page.confidence,
                        provider=document.provider,
                        rows_json=json.dumps(page.rows, ensure_ascii=False) if page.rows else None,
                    )
                )
        save(progress=65, stage="Checking policy, rules and fraud signals")

        def policy_lookup(extraction: ExtractionOutput) -> tuple[dict[str, Any], list[str]]:
            fallback = policy_from_documents(extraction, claim.policy_number)
            if not settings.core_configured:
                extraction.warnings.append("The SOAP core is not configured; member facts came from the claim documents.")
                return fallback, []
            try:
                policy = get_core_client().get_policy(claim.policy_number)
            except CoreError as error:
                if error.retryable and attempt < settings.job_max_attempts:
                    raise  # the whole job is retried rather than guessing without waiting-period dates
                extraction.warnings.append(f"The core system did not confirm this policy ({error.code}).")
                audit("core.policy_unavailable", "Policy lookup failed; the claim goes to an officer", {"error": str(error)[:300]})
                return fallback, ["core_unavailable"]
            audit("core.policy_fetched", "Member and policy facts read from the core system", {"policyNumber": claim.policy_number})
            return policy, []

        result, _, prints, usage = evaluate(
            analyzed, policy_lookup, lambda prints: find_duplicate(session, claim_pk, prints), network=network, mark=mark
        )
        save(progress=85, stage="Interpreting policy clauses")
        interpretation = reason_about_clauses(result)
        mark("clause_interpretation")
        if interpretation:
            usage = {key: usage[key] + interpretation[1][key] for key in usage}
        pages = sum(len(document.pages) for document in analyzed)
        cost = (
            pages * settings.ocr_cost_per_page_inr
            + usage["input"] / 1000 * settings.llm_input_cost_per_1k_inr
            + usage["output"] / 1000 * settings.llm_output_cost_per_1k_inr
        )
        result.update(
            {
                "evaluated_at": datetime.now(UTC).isoformat(),
                "clause_interpretation": interpretation[0] if interpretation else None,
                "telemetry": {
                    "steps": steps,
                    "pages": pages,
                    "ocrProvider": analyzed[0].provider,
                    "inputTokens": usage["input"],
                    "outputTokens": usage["output"],
                    "estimatedCostInr": round(cost, 2),
                },
            }
        )
        elapsed = round((time.monotonic() - started) * 1000)
        save_fingerprints(session, claim_pk, prints)
        record_audit(
            session,
            claim_pk,
            "system",
            "claim.ready",
            f"Automated recommendation: {result['decision']}",
            {
                "decision": result["decision"],
                "payableAmount": result["payable_amount"],
                "rulesVersion": result["rules_version"],
                "appliedClauses": result["applied_rules"],
                "fraudFlags": result["fraud_flags"],
                "reviewFlags": result["review_flags"],
                "latencyMs": elapsed,
            },
        )
        save(
            status="ready",
            progress=100,
            stage="Ready for officer review",
            decision=result["decision"],
            payable_amount=result["payable_amount"],
            fields_json=json.dumps(result["fields"], ensure_ascii=False),
            result_json=json.dumps(result, ensure_ascii=False),
            policy_json=json.dumps(result["policy"]),
            processing_ms=elapsed,
            cost_paise=round(cost * 100),
            completed_at=utcnow(),
            lease_token=None,
        )
        return False
    except LeaseLost:
        session.rollback()
        return False
    except Exception as error:
        session.rollback()
        claim = find_claim_by_id(session, claim_pk)
        if claim is None:
            return False
        session.refresh(claim)
        if claim.lease_token != token:
            return False
        again = transient(error) and claim.attempts < settings.job_max_attempts
        claim.status, claim.stage = ("queued", "Waiting to retry") if again else ("failed", "Processing failed")
        claim.error = str(error)[:2000]
        claim.lease_token = claim.lease_until = None
        claim.processing_ms = round((time.monotonic() - started) * 1000)
        record_audit(
            session,
            claim_pk,
            "system",
            "processing.retry_scheduled" if again else "processing.failed",
            str(error)[:1000],
            {"attempt": claim.attempts},
        )
        session.commit()
        return again
    finally:
        session.close()
