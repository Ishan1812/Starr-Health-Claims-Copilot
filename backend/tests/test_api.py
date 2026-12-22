"""End-to-end tests: scanned files in, decision in the (mock) core out."""

import functools
import json
import shutil
import threading
import time
import uuid
from datetime import timedelta
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

import pytest
from conftest import CORE, ROOT
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from backend.db import SessionLocal, ensure_schema
from backend.main import app
from backend.models import AuditEvent, Claim
from backend.services import processor
from backend.services.types import ClaimFile

SAMPLES = json.loads((ROOT / "samples" / "index.json").read_text(encoding="utf-8"))["claims"]
needs_ocr = pytest.mark.skipif(shutil.which("tesseract") is None, reason="Tesseract is not installed")
api = TestClient(app)


class QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *_):
        pass


@pytest.fixture(scope="module")
def files():
    server = ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(QuietHandler, directory=ROOT / "samples"))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()


def submit(files, sample, claim_id):
    urls = [f"{files}/{sample['claim_id']}/{name}" for name in sample["files"]]
    response = api.post(
        "/api/eval/claims", json={"claim_id": claim_id, "policy_number": sample["policy_number"], "files": urls, "network": True}
    )
    assert response.status_code == 202
    return api.get(response.json()["status_url"]).json()


def workbench_id(claim_id):
    return next(item["id"] for item in api.get("/api/workbench/claims").json() if item["claimId"] == claim_id)


@needs_ocr
@pytest.mark.parametrize("sample", SAMPLES, ids=[item["claim_id"] for item in SAMPLES])
def test_evaluator_hook_on_scans_and_photos(files, sample):
    body = submit(files, sample, sample["claim_id"])
    assert body["status"] == "ready", body
    result = body["result"]
    assert set(result) == {"decision", "payable_amount", "fields", "fraud_flags"}
    assert set(result["fields"]) == {"patient_name", "admission_date", "discharge_date", "diagnosis", "total_billed"}
    assert {key: result[key] for key in sample["expected"]} == sample["expected"]


@needs_ocr
def test_same_bill_on_a_second_claim_is_caught_and_the_original_stays_clean(files):
    first = submit(files, SAMPLES[0], "ORIGINAL-1")
    assert first["result"]["fraud_flags"] in ([], ["duplicate_bill"])  # another test may have used this bill first
    second = submit(files, SAMPLES[0], "COPY-1")
    assert second["result"]["decision"] == "query"
    assert second["result"]["fraud_flags"] == ["duplicate_bill"]


@needs_ocr
def test_officer_flow_from_evidence_to_core(files):
    submit(files, SAMPLES[1], "FLOW-1")
    pk = workbench_id("FLOW-1")
    claim = api.get(f"/api/workbench/claims/{pk}").json()
    for source in claim["result"]["field_sources"].values():
        assert len(source["box"]) == 4
        page = next(d for d in claim["documents"] if d["fileName"] == source["fileName"] and d["pageNumber"] == source["pageNumber"])
        assert api.get(page["imageUrl"]).content[:2] == b"\xff\xd8"
    officer = {"officer": "Test Officer"}
    override = {**officer, "decision": "partial", "payable_amount": 20_000, "reason": "Implant invoice checked with the hospital"}
    assert api.post(f"/api/workbench/claims/{pk}/override", json={**override, "payable_amount": 10_000_000}).status_code == 422
    overridden = api.post(f"/api/workbench/claims/{pk}/override", json=override).json()
    steps = overridden["result"]["calculation"]
    assert overridden["payableAmount"] == steps[-1]["amount"] == sum(step["amount"] for step in steps[:-1]) == 20_000
    before = len(CORE.requests)
    sent = api.post(f"/api/workbench/claims/{pk}/submit-core", json={**officer, "remarks": "Checked"}).json()
    again = api.post(f"/api/workbench/claims/{pk}/submit-core", json={**officer, "remarks": "Different words"}).json()
    assert sent["referenceNumber"] == again["referenceNumber"]
    assert len(CORE.requests) == before + 1
    assert api.post(f"/api/workbench/claims/{pk}/reconcile", json=officer).json()["matched"] is True
    CORE.decisions["FLOW-1"]["PayableAmount"] = "1"
    assert api.post(f"/api/workbench/claims/{pk}/reconcile", json=officer).json()["matched"] is False
    assert api.get("/api/workbench/metrics").json()["decided"] >= 1
    chat = api.post(f"/api/workbench/claims/{pk}/chat", json={"question": "What is the diagnosis?"}).json()
    assert "Cataract" in chat["answer"]


@needs_ocr
def test_audit_chain_detects_an_edit(files):
    submit(files, SAMPLES[4], "AUDIT-1")
    pk = workbench_id("AUDIT-1")
    assert api.get(f"/api/workbench/claims/{pk}").json()["auditIntact"] is True
    with SessionLocal() as session:
        event = session.scalar(select(AuditEvent).where(AuditEvent.claim_pk == pk, AuditEvent.action == "claim.ready"))
        event.reason = "Automated recommendation: approve"
        session.commit()
    assert api.get(f"/api/workbench/claims/{pk}").json()["auditIntact"] is False


@needs_ocr
def test_browser_upload_in_parts():
    refs = []
    for name in SAMPLES[2]["files"]:
        data, upload_id = (ROOT / "samples" / SAMPLES[2]["claim_id"] / name).read_bytes(), uuid.uuid4().hex
        for position in range(0, len(data), 100_000):
            part = data[position : position + 100_000]
            assert api.put(f"/api/uploads/{upload_id}/{position // 100_000}", content=part).status_code == 200
        refs.append({"upload_id": upload_id, "file_name": name})
    body = {"policy_number": SAMPLES[2]["policy_number"], "claim_id": "UPLOAD-1", "files": refs}
    assert api.post("/api/claims", json=body).status_code == 202
    assert api.get(f"/api/workbench/claims/{workbench_id('UPLOAD-1')}").json()["status"] == "ready"
    assert api.post("/api/claims", json=body).status_code == 409


def queue(claim_id):
    ensure_schema()
    return processor.enqueue_claim(
        claim_id, "DEMO0001", [ClaimFile("a.txt", "text/plain", source_url="https://example.invalid/a.txt")], True
    )


def test_a_crashed_worker_is_replaced(monkeypatch):
    pk = queue("CRASH-1")
    assert processor.take_lease(pk)
    assert processor.take_lease(pk) == ""  # someone is working on it
    with SessionLocal() as session:
        session.execute(update(Claim).where(Claim.id == pk).values(lease_until=processor.utcnow() - timedelta(seconds=1)))
        session.commit()
    assert pk in processor.stalled_claims()
    assert processor.take_lease(pk)


def test_a_frozen_worker_is_replaced_but_a_slow_one_is_not(monkeypatch):
    monkeypatch.setattr(processor.get_settings(), "job_lease_seconds", 1)
    pk = queue("SLOW-1")
    token = processor.take_lease(pk)
    with processor.heartbeat(pk, token):
        time.sleep(1.8)
        assert processor.take_lease(pk) == ""  # slow, but alive
    time.sleep(1.2)
    assert processor.take_lease(pk)


def test_on_vercel_the_poll_finishes_a_stalled_job(monkeypatch):
    from backend import main

    pk = queue("VERCEL-1")
    with SessionLocal() as session:
        session.execute(update(Claim).where(Claim.id == pk).values(updated_at=processor.utcnow() - timedelta(minutes=1)))
        session.commit()

    def finish(claim_pk):
        with SessionLocal() as session:
            session.execute(update(Claim).where(Claim.id == claim_pk).values(status="failed", error="done in the request"))
            session.commit()

    monkeypatch.setattr(main.settings, "vercel", "1")
    monkeypatch.setattr(main, "process_claim", finish)
    assert api.get("/api/eval/claims/VERCEL-1").json() == {"status": "failed", "error": "done in the request"}


def test_hosted_database_addresses():
    from backend.db import normalized_database_url

    assert (
        normalized_database_url("postgres://u:p@host:6543/postgres?sslmode=require&supa=base-pooler.x")
        == "postgresql+psycopg://u:p@host:6543/postgres?sslmode=require"
    )
    for password in ("p@ss/1", "p%40ss%2F1"):
        assert normalized_database_url(f"postgresql://u.x:{password}@host:6543/db") == "postgresql+psycopg://u.x:p%40ss%2F1@host:6543/db"


def test_transient_failure_retries_then_reports(monkeypatch):
    calls = []

    def broken(claim):
        calls.append(claim.attempts)
        raise RuntimeError("connection reset")

    monkeypatch.setattr(processor, "hydrate_files", broken)
    monkeypatch.setattr(processor.time, "sleep", lambda _: None)
    pk = queue("RETRY-1")
    processor.process_claim(pk)
    assert calls == [1, 2, 3]
    body = api.get("/api/eval/claims/RETRY-1").json()
    assert body["status"] == "failed"
    assert "connection reset" in body["error"]


def test_private_document_hosts_are_blocked():
    api.post(
        "/api/eval/claims",
        json={"claim_id": "SSRF-1", "policy_number": "X", "files": ["https://169.254.169.254/latest/meta-data"], "network": True},
    )
    assert api.get("/api/eval/claims/SSRF-1").json()["error"] == "Private document hosts are blocked"


def test_frontend_route_cannot_read_project_files():
    response = api.get("/..%2f..%2frequirements.txt")
    assert "fastapi==" not in response.text


def test_unknown_policy_goes_to_an_officer(files):
    if shutil.which("tesseract") is None:
        pytest.skip("Tesseract is not installed")
    body = submit(files, {**SAMPLES[3], "policy_number": "UNKNOWN-9"}, "NOPOLICY-1")
    assert body["result"]["decision"] == "query"


def test_health_names_what_is_connected_without_showing_values():
    body = api.get("/api/health").json()
    assert (body["ok"], body["database"], body["languageModel"], body["core"], body["testHook"]) == (True, "ok", "missing", "set", "on")


def test_demo_claims_do_not_count_as_earlier_copies():
    from backend.repository import find_duplicate, save_fingerprints

    prints = [("number", "ONLYDEMO123")]
    ensure_schema()
    files = [ClaimFile("a.txt", "text/plain", source_url="https://example.invalid/a.txt")]
    ids = [processor.enqueue_claim(f"DUP-{demo}-{n}", "P", files, True, is_demo=demo) for n, demo in enumerate([True, False, False])]
    with SessionLocal() as session:
        for pk in ids[:2]:
            save_fingerprints(session, pk, prints)
        session.commit()
        assert find_duplicate(session, ids[1], prints) == ""
        assert find_duplicate(session, ids[2], prints) == "DUP-False-1"
