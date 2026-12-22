import asyncio
import contextlib
import json
import re
import time
import uuid
from collections import defaultdict
from datetime import UTC, datetime
from pathlib import Path
from statistics import median
from typing import Any

from fastapi import BackgroundTasks, Depends, FastAPI, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from .config import get_settings
from .db import SessionLocal, ensure_schema, get_session
from .models import AuditEvent, Claim, CoreSubmission, Document
from .repository import (
    find_claim_by_claim_id,
    find_claim_by_id,
    latest_core_submission,
    list_audit,
    list_claims,
    list_documents,
    parse_json,
    record_audit,
    verify_audit,
)
from .schemas import ChatRequest, CoreSubmitRequest, EvalClaimRequest, OverrideRequest, UploadClaimRequest
from .services.core_client import CoreError, decision_request_id, get_core_client
from .services.foundry import officer_chat
from .services.images import page_jpeg
from .services.policies import RULES_VERSION, rule_books
from .services.processor import enqueue_claim, process_claim, run_stalled, stalled_claims, utcnow
from .services.storage import CHUNK, delete_file, file_size, get_file, put_chunk, put_file
from .services.types import ClaimFile, OcrDocument, OcrPage

settings = get_settings()


@contextlib.asynccontextmanager
async def lifespan(_: FastAPI):
    """On a long-running server, sweep for jobs left behind by a crash. Serverless instances recover on polls instead."""
    sweeper = None if settings.vercel else asyncio.create_task(sweep())
    yield
    if sweeper:
        sweeper.cancel()


async def sweep() -> None:
    while True:
        try:
            await asyncio.to_thread(ensure_schema)
            await asyncio.to_thread(run_stalled)
        except Exception as error:
            print(json.dumps({"ts": time.time(), "event": "sweep_failed", "error": str(error)[:300]}), flush=True)
        await asyncio.sleep(20)


app = FastAPI(
    title="Starr Health Claims Copilot", version="2.0.0", docs_url="/api/docs", openapi_url="/api/openapi.json", lifespan=lifespan
)


@app.middleware("http")
async def observability(request: Request, call_next):
    request_id = str(uuid.uuid4())
    started = time.monotonic()
    response = await call_next(request)
    response.headers["X-Request-Id"] = request_id
    if request.url.path.startswith("/api/"):
        print(
            json.dumps(
                {
                    "ts": time.time(),
                    "requestId": request_id,
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "durationMs": round((time.monotonic() - started) * 1000),
                }
            ),
            flush=True,
        )
    return response


@app.middleware("http")
async def security_headers(request: Request, call_next):
    response = await call_next(request)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    response.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    return response


def resume(claim_pk: int, background: BackgroundTasks) -> None:
    """Take over a stalled job. A serverless host may stop work once it has answered, so there the job runs first."""
    if settings.vercel:
        process_claim(claim_pk)
    else:
        background.add_task(process_claim, claim_pk)


def iso(value: Any) -> str | None:
    return value.replace(tzinfo=UTC).isoformat() if isinstance(value, datetime) else None


def summary(claim: Claim) -> dict[str, Any]:
    result = parse_json(claim.result_json, None) or {}
    fields = parse_json(claim.fields_json, result.get("fields")) or {}
    return {
        "id": claim.id,
        "claimId": claim.claim_id,
        "policyNumber": claim.policy_number,
        "status": claim.status,
        "progress": claim.progress,
        "stage": claim.stage,
        "decision": claim.decision,
        "payableAmount": claim.payable_amount,
        "patientName": fields.get("patient_name", ""),
        "diagnosis": fields.get("diagnosis", ""),
        "totalBilled": fields.get("total_billed", 0),
        "fraudFlags": result.get("fraud_flags", []),
        "reviewFlags": result.get("review_flags", []),
        "plan": (result.get("policy") or {}).get("plan", ""),
        "createdAt": iso(claim.created_at),
        "updatedAt": iso(claim.updated_at),
        "processingMs": claim.processing_ms,
        "decidedBy": claim.decided_by,
        "decidedAt": iso(claim.decided_at),
    }


def detail(claim: Claim, session: Session) -> dict[str, Any]:
    events = list_audit(session, claim.id)
    core = latest_core_submission(session, claim.id)
    return {
        **summary(claim),
        "result": parse_json(claim.result_json, None),
        "error": claim.error,
        "documents": [
            {
                "id": document.id,
                "fileName": document.file_name,
                "documentType": document.document_type,
                "pageNumber": document.page_number,
                "text": document.extracted_text,
                "confidence": document.confidence,
                "url": f"/api/documents/{document.id}/file" if document.storage_key else None,
                "imageUrl": f"/api/documents/{document.id}/page.jpg" if document.storage_key else None,
            }
            for document in list_documents(session, claim.id)
        ],
        "audit": [
            {
                "id": event.id,
                "actor": event.actor,
                "action": event.action,
                "reason": event.reason,
                "payload": parse_json(event.payload_json, {}),
                "createdAt": event.occurred_at or iso(event.created_at),
                "hash": (event.event_hash or "")[:12],
            }
            for event in reversed(events)
        ],
        "auditIntact": verify_audit(events),
        "coreReference": core.reference_number if core else None,
        "coreStatus": core.status if core else None,
    }


def ready_claim(session: Session, claim_id: int) -> Claim:
    claim = find_claim_by_id(session, claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    if claim.status != "ready" or not claim.result_json or not claim.decision or claim.payable_amount is None:
        raise HTTPException(409, "This claim is still being processed")
    return claim


@app.get("/api/health")
def health() -> Any:
    """Says what is connected, so a missing or mistyped setting shows up right after a deployment."""
    database = "ok"
    try:
        ensure_schema()
        with SessionLocal() as session:
            session.execute(select(func.count(Claim.id)))
    except Exception as error:
        text = str(error).lower()
        database = (
            "wrong password or user name"
            if "password" in text or "tenant or user" in text or "access denied" in text
            else "address not reachable"
            if "resolve" in text or "connection" in text or "timeout" in text
            else "error"
        )
        print(json.dumps({"ts": time.time(), "event": "database_unavailable", "error": type(error).__name__}), flush=True)
    body = {
        "ok": database == "ok",
        "service": "starr-claims-copilot",
        "rulesVersion": RULES_VERSION,
        "database": database,
        "ocr": "azure" if settings.azure_ocr_configured else "missing" if settings.vercel else "local",
        "languageModel": "set" if settings.foundry_configured else "missing",
        "core": "set" if settings.core_configured else "missing",
        "testHook": "on" if settings.eval_enabled else "off",
    }
    return JSONResponse(body, status_code=200 if body["ok"] else 503)


# --------------------------------------------------------------------------- automated test hook


def public_base(request: Request) -> str:
    if settings.public_base_url:
        return settings.public_base_url.rstrip("/")
    scheme = request.headers.get("x-forwarded-proto", request.url.scheme).split(",")[0].strip()
    host = request.headers.get("x-forwarded-host", request.headers.get("host", request.url.netloc)).split(",")[0].strip()
    return f"{scheme}://{host}"


@app.post("/api/eval/claims", status_code=202)
def eval_submit(payload: EvalClaimRequest, request: Request, background: BackgroundTasks, session: Session = Depends(get_session)):
    if not settings.eval_enabled:
        raise HTTPException(404, "Not Found")
    files = [ClaimFile(Path(url.split("?")[0]).name or "document.pdf", "application/octet-stream", source_url=url) for url in payload.files]
    claim_pk = enqueue_claim(payload.claim_id, payload.policy_number.strip(), files, payload.network)
    if claim_pk is not None:
        background.add_task(process_claim, claim_pk)
    return {"status_url": f"{public_base(request)}/api/eval/claims/{payload.claim_id}"}


@app.get("/api/eval/claims/{claim_id}")
def eval_status(claim_id: str, background: BackgroundTasks, session: Session = Depends(get_session)):
    if not settings.eval_enabled:
        raise HTTPException(404, "Not Found")
    claim = find_claim_by_claim_id(session, claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    if claim.id in stalled_claims(50):  # its worker died: this poll takes the job over
        resume(claim.id, background)
        session.refresh(claim)
    if claim.status == "failed":
        return {"status": "failed", "error": claim.error}
    if claim.status != "ready" or not claim.result_json:
        return {"status": claim.status, "progress": claim.progress}
    result = parse_json(claim.result_json, {})
    return {
        "status": "ready",
        "result": {key: result.get(key) for key in ("decision", "payable_amount", "fields", "fraud_flags")},
    }


# --------------------------------------------------------------------------- uploads

SUPPORTED = re.compile(r"\.(pdf|jpe?g|png|tiff?)$", re.IGNORECASE)
MAX_FILE, MAX_CLAIM = 25 * 1024 * 1024, 100 * 1024 * 1024


def new_claim_id(session: Session, requested: str) -> str:
    claim_id = re.sub(r"[^A-Za-z0-9_-]", "", requested.strip()) or f"WEB-{int(time.time() * 1000):X}"
    if find_claim_by_claim_id(session, claim_id):
        raise HTTPException(409, f"Claim {claim_id} already exists. Leave the claim ID empty or use another one.")
    return claim_id


@app.put("/api/uploads/{upload_id}/{position}")
async def upload_chunk(upload_id: str, position: int, request: Request, session: Session = Depends(get_session)):
    """Receive one part of a file. Serverless hosts cap request size, so the browser sends large scans in parts."""
    if not re.fullmatch(r"[a-f0-9]{32}", upload_id) or not 0 <= position <= MAX_FILE // CHUNK:
        raise HTTPException(400, "Invalid upload part")
    data = await request.body()
    if not 0 < len(data) <= CHUNK:
        raise HTTPException(413, "Upload part is empty or too large")
    put_chunk(session, f"upload-{upload_id}", position, data)
    session.commit()
    return {"received": len(data)}


@app.post("/api/claims", status_code=202)
def create_uploaded_claim(payload: UploadClaimRequest, background: BackgroundTasks, session: Session = Depends(get_session)):
    claim_id, total, files = new_claim_id(session, payload.claim_id), 0, []
    for item in payload.files:
        if not SUPPORTED.search(item.file_name):
            raise HTTPException(400, f"{item.file_name} is not a supported PDF or image")
        key = f"upload-{item.upload_id}"
        size = file_size(session, key)
        total += size
        if not size:
            raise HTTPException(400, f"{item.file_name} did not finish uploading")
        if size > MAX_FILE or total > MAX_CLAIM:
            raise HTTPException(413, "Files are limited to 25 MB each and 100 MB per claim")
        files.append(ClaimFile(item.file_name, item.content_type, storage_key=put_file(session, get_file(session, key) or b"")))
        delete_file(session, key)
    session.commit()
    claim_pk = enqueue_claim(claim_id, payload.policy_number.strip(), files, payload.network)
    if claim_pk is not None:
        background.add_task(process_claim, claim_pk)
    return {"claimId": claim_id, "status": "queued"}


@app.post("/api/claims/upload", status_code=202)
async def upload_claim(
    background: BackgroundTasks,
    policyNumber: str = Form(...),
    claimId: str = Form(""),
    network: bool = Form(True),
    files: list[UploadFile] = File(...),
    session: Session = Depends(get_session),
):
    """Single-request multipart upload for scripts and on-prem use."""
    claim_id, total, prepared = new_claim_id(session, claimId), 0, []
    if len(files) > 40:
        raise HTTPException(400, "A maximum of 40 files is supported")
    for upload in files:
        name, data = upload.filename or "document.pdf", await upload.read()
        total += len(data)
        if not SUPPORTED.search(name):
            raise HTTPException(400, f"{name} is not a supported PDF or image")
        if not data or len(data) > MAX_FILE or total > MAX_CLAIM:
            raise HTTPException(413, "Files must not be empty and are limited to 25 MB each and 100 MB per claim")
        prepared.append(ClaimFile(name, upload.content_type or "application/octet-stream", storage_key=put_file(session, data)))
    claim_pk = enqueue_claim(claim_id, policyNumber.strip(), prepared, network)
    if claim_pk is not None:
        background.add_task(process_claim, claim_pk)
    return {"claimId": claim_id, "status": "queued"}


# --------------------------------------------------------------------------- evidence


def original(session: Session, document_id: int) -> tuple[Document, bytes]:
    document = session.get(Document, document_id)
    data = get_file(session, document.storage_key) if document and document.storage_key else None
    if document is None or data is None:
        raise HTTPException(404, "The original file is not available")
    return document, data


@app.get("/api/documents/{document_id}/file")
def document_file(document_id: int, session: Session = Depends(get_session)):
    document, data = original(session, document_id)
    media = (
        document.content_type
        if document.content_type in {"application/pdf", "image/jpeg", "image/png", "image/tiff"}
        else "application/octet-stream"
    )
    return Response(data, media_type=media, headers={"Content-Disposition": "inline", "Cache-Control": "private, max-age=3600"})


@app.get("/api/documents/{document_id}/page.jpg")
def document_page(document_id: int, session: Session = Depends(get_session)):
    document, data = original(session, document_id)
    try:
        image = page_jpeg(data, document.page_number)
    except Exception as error:
        raise HTTPException(422, "This page could not be rendered") from error
    return Response(image, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


# --------------------------------------------------------------------------- workbench


@app.get("/api/workbench/claims")
def workbench_claims(background: BackgroundTasks, session: Session = Depends(get_session)):
    for claim_pk in stalled_claims(1 if settings.vercel else 2):
        resume(claim_pk, background)
    return [summary(claim) for claim in list_claims(session)]


@app.get("/api/workbench/metrics")
def workbench_metrics(session: Session = Depends(get_session)):
    rows = list_claims(session)
    ready = [row for row in rows if row.status == "ready"]
    decided = [row for row in ready if row.decided_at]
    waiting = [row for row in ready if not row.decided_at]
    now = utcnow()

    def seconds(start: Any, end: Any) -> float:
        return max(0.0, (end - start).total_seconds())

    by_step: dict[str, list[int]] = defaultdict(list)
    for row in ready:
        for step in (parse_json(row.result_json, {}).get("telemetry") or {}).get("steps", []):
            by_step[step["name"]].append(step["durationMs"])
    overridden = session.scalar(select(func.count(func.distinct(AuditEvent.claim_pk))).where(AuditEvent.action == "officer.override")) or 0
    processing = [row.processing_ms for row in ready if row.processing_ms]
    return {
        "total": len(rows),
        "ready": len(ready),
        "awaitingDecision": len(waiting),
        "decided": len(decided),
        "processing": sum(row.status in {"queued", "processing"} for row in rows),
        "failed": sum(row.status == "failed" for row in rows),
        "queries": sum(row.decision == "query" for row in waiting),
        "medianProcessingMs": round(median(processing)) if processing else 0,
        "medianTurnaroundMs": round(median(seconds(row.created_at, row.decided_at) for row in decided) * 1000) if decided else 0,
        "oldestWaitingMs": round(max(seconds(row.created_at, now) for row in waiting) * 1000) if waiting else 0,
        "overrides": overridden,
        "overrideRate": overridden / len(decided) if decided else 0,
        "estimatedCostInr": round(sum(row.cost_paise for row in ready) / 100, 2),
        "stepLatencyMs": {name: round(median(values)) for name, values in by_step.items()},
    }


@app.get("/api/workbench/capabilities")
def capabilities():
    return {
        "coreConfigured": settings.core_configured,
        "foundryConfigured": settings.foundry_configured,
        "azureOcrConfigured": settings.azure_ocr_configured,
        "rulesVersion": RULES_VERSION,
    }


@app.get("/api/workbench/rules")
def workbench_rules():
    """Every rule version in force, so an officer can see what changed and from when."""
    return rule_books()


@app.get("/api/workbench/claims/{claim_id}")
def workbench_detail(claim_id: int, session: Session = Depends(get_session)):
    claim = find_claim_by_id(session, claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    return detail(claim, session)


@app.post("/api/workbench/claims/{claim_id}/retry", status_code=202)
def retry_claim(claim_id: int, background: BackgroundTasks, session: Session = Depends(get_session)):
    claim = find_claim_by_id(session, claim_id)
    if not claim:
        raise HTTPException(404, "Claim not found")
    if claim.status != "failed":
        raise HTTPException(409, "Only a failed claim can be retried")
    claim.status, claim.stage, claim.progress, claim.attempts, claim.error = "queued", "Queued", 0, 0, None
    record_audit(session, claim.id, "officer", "claim.requeued", "Retry requested from the workbench")
    session.commit()
    background.add_task(process_claim, claim.id)
    return {"status": "queued"}


@app.post("/api/workbench/claims/{claim_id}/override")
def override_claim(claim_id: int, payload: OverrideRequest, session: Session = Depends(get_session)):
    claim = ready_claim(session, claim_id)
    billed = summary(claim)["totalBilled"] or 0
    if payload.decision == "reject" and payload.payable_amount != 0:
        raise HTTPException(422, "A rejected claim must have a payable amount of 0")
    if payload.decision in {"approve", "partial"} and payload.payable_amount == 0:
        raise HTTPException(422, "An approved claim needs a payable amount above 0")
    if billed and payload.payable_amount > billed:
        raise HTTPException(422, f"The payable amount cannot exceed the billed total of ₹{billed:,}")
    result = parse_json(claim.result_json, {})
    change = {
        "previousDecision": claim.decision,
        "previousAmount": claim.payable_amount,
        "newDecision": payload.decision,
        "newAmount": payload.payable_amount,
    }
    result["officer_override"] = {
        "officer": payload.officer,
        "reason": payload.reason,
        "at": datetime.now(UTC).isoformat(),
        "previousDecision": claim.decision,
        "previousAmount": claim.payable_amount,
    }
    result["decision"], result["payable_amount"] = payload.decision, payload.payable_amount
    steps, difference = result.get("calculation") or [], payload.payable_amount - (claim.payable_amount or 0)
    if steps and difference:  # keep the steps adding up to the figure the officer chose
        steps.insert(-1, {"label": f"Override by {payload.officer}", "amount": difference, "clause": ""})
        steps[-1]["amount"] = payload.payable_amount
    record_audit(session, claim.id, payload.officer, "officer.override", payload.reason, change)
    claim.decision, claim.payable_amount, claim.stage = payload.decision, payload.payable_amount, "Overridden by officer"
    claim.result_json = json.dumps(result, ensure_ascii=False)
    claim.decided_by = claim.decided_at = None  # the new figure still has to be confirmed and sent to the core
    session.commit()
    return detail(claim, session)


@app.post("/api/workbench/claims/{claim_id}/submit-core")
def submit_core(claim_id: int, payload: CoreSubmitRequest, session: Session = Depends(get_session)):
    """The officer's decision: recorded first, then pushed to the core with an idempotency key."""
    claim = ready_claim(session, claim_id)
    decision, amount = claim.decision or "", claim.payable_amount or 0
    if claim.decided_at is None:
        claim.decided_by, claim.decided_at = payload.officer, utcnow()
        record_audit(
            session,
            claim.id,
            payload.officer,
            "officer.decision_confirmed",
            payload.remarks,
            {"decision": decision, "payableAmount": amount},
        )
    if not settings.core_configured:
        claim.stage = "Decision recorded"
        session.commit()
        return {"status": "recorded_locally", "referenceNumber": "", "coreConfigured": False}
    revision = (
        session.scalar(select(func.count(AuditEvent.id)).where(AuditEvent.claim_pk == claim.id, AuditEvent.action == "officer.override"))
        or 0
    )
    request_id = decision_request_id(claim.claim_id, decision, amount, revision)
    session.commit()
    submission = session.scalar(select(CoreSubmission).where(CoreSubmission.request_id == request_id))
    if submission and submission.reference_number:
        return {
            "status": submission.status,
            "referenceNumber": submission.reference_number,
            "coreConfigured": True,
            "alreadySubmitted": True,
        }
    if not submission:
        try:
            submission = CoreSubmission(claim_pk=claim.id, request_id=request_id, status="submitting", response_json="{}")
            session.add(submission)
            session.commit()
        except IntegrityError:  # a double click reached another instance first; the core will see the same RequestId
            session.rollback()
            submission = session.scalar(select(CoreSubmission).where(CoreSubmission.request_id == request_id))
    record_audit(
        session,
        claim.id,
        payload.officer,
        "core.submit_started",
        payload.remarks,
        {"requestId": request_id, "decision": decision, "payableAmount": amount},
    )
    session.commit()
    try:
        response = get_core_client().submit_decision(claim.claim_id, decision, amount, payload.remarks, request_id)
    except CoreError as error:
        submission.status, submission.response_json = "failed", json.dumps({"error": str(error)[:1000]})
        claim.stage = "Core submission failed"
        record_audit(session, claim.id, payload.officer, "core.submit_failed", str(error)[:1000], {"requestId": request_id})
        session.commit()
        raise HTTPException(
            502, "The core system did not accept the decision. Your decision is saved and can be sent again safely."
        ) from error
    submission.status = response.get("status") or "submitted"
    submission.reference_number = response.get("referenceNumber") or None
    submission.response_json = json.dumps(response)
    claim.stage = f"Submitted to core · {submission.reference_number or 'no reference'}"
    record_audit(
        session,
        claim.id,
        payload.officer,
        "core.submit_succeeded",
        payload.remarks,
        {"requestId": request_id, "referenceNumber": submission.reference_number, "status": submission.status},
    )
    session.commit()
    return {"status": submission.status, "referenceNumber": submission.reference_number, "coreConfigured": True}


@app.post("/api/workbench/claims/{claim_id}/reconcile")
def reconcile(claim_id: int, payload: CoreSubmitRequest, session: Session = Depends(get_session)):
    """Read the claim back from the core and compare it with what we sent."""
    claim = ready_claim(session, claim_id)
    if not settings.core_configured:
        raise HTTPException(412, "The SOAP core is not configured")
    submission = latest_core_submission(session, claim.id)
    try:
        status = get_core_client().get_claim_status(claim.claim_id)
    except CoreError as error:
        raise HTTPException(502, f"The core system could not be read ({error.code})") from error
    differences = []
    if status["payableAmount"] != claim.payable_amount:
        differences.append(f"amount in core is ₹{status['payableAmount']:,}, expected ₹{claim.payable_amount:,}")
    if status["decision"] and status["decision"] != claim.decision:
        differences.append(f"decision in core is {status['decision']}, expected {claim.decision}")
    if (
        submission
        and submission.reference_number
        and status["referenceNumber"]
        and submission.reference_number != status["referenceNumber"]
    ):
        differences.append("reference numbers differ")
    outcome = {**status, "matched": not differences, "differences": differences}
    if submission and not differences:
        submission.status = status["status"] or submission.status
        submission.reference_number = submission.reference_number or status["referenceNumber"] or None
    record_audit(
        session,
        claim.id,
        payload.officer,
        "core.reconciled" if not differences else "core.reconcile_mismatch",
        "Core matches the officer decision" if not differences else "; ".join(differences),
        outcome,
    )
    session.commit()
    return outcome


@app.post("/api/workbench/claims/{claim_id}/chat")
def claim_chat(claim_id: int, payload: ChatRequest, session: Session = Depends(get_session)):
    claim = ready_claim(session, claim_id)
    documents = [
        OcrDocument(
            row.file_name,
            row.content_type,
            row.sha256,
            row.document_type,
            row.provider,
            [OcrPage(row.page_number, row.extracted_text, row.confidence)],
        )
        for row in list_documents(session, claim.id)
    ]
    answer = officer_chat(payload.question, documents, parse_json(claim.result_json, {}))
    record_audit(
        session, claim.id, "officer", "copilot.chat", payload.question, {"mode": answer["mode"], "answer": answer["answer"][:1500]}
    )
    session.commit()
    return answer


backend_file = Path(__file__).resolve()
frontend_dir = (
    backend_file.parent.parent / "public" if backend_file.parent.parent.name == "dist" else backend_file.parent.parent / "dist" / "public"
)


@app.get("/{path:path}", include_in_schema=False)
def frontend(path: str):
    if path.startswith("api/"):
        return JSONResponse({"error": "Not Found"}, status_code=404)
    target = (frontend_dir / path).resolve()
    if path and target.is_file() and target.is_relative_to(frontend_dir.resolve()):
        return FileResponse(target)
    index = frontend_dir / "index.html"
    if index.is_file():
        return FileResponse(index)
    return JSONResponse({"error": "Frontend build not found. Run npm run build:client."}, status_code=503)
