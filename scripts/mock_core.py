"""A local stand-in for the SOAP core: slow answers, expiring sessions, busy faults and idempotent writes.

Used by the tests, by Docker Compose when no real core is configured, and for demos. It is not Starr's sandbox.
"""

from __future__ import annotations

import json
import os
import random
import re
import threading
import time
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent


def tag(xml: str, name: str) -> str:
    match = re.search(rf"<(?:\w+:)?{name}>(.*?)</(?:\w+:)?{name}>", xml, re.DOTALL)
    return match.group(1).strip() if match else ""


class Core:
    def __init__(self, delay: tuple[float, float] = (0.2, 0.6), busy_rate: float = 0.1, calls_per_session: int = 8, seed: int = 7) -> None:
        self.delay, self.busy_rate, self.calls_per_session = delay, busy_rate, calls_per_session
        self.random, self.lock = random.Random(seed), threading.Lock()
        self.sessions: dict[str, int] = {}
        self.decisions: dict[str, dict] = {}
        self.requests: dict[str, dict] = {}
        self.log: list[str] = []
        sample, gold = ROOT / "samples" / "index.json", ROOT / "evals" / "fixtures" / "gold_claims.json"
        self.policies = (
            {number: facts for number, facts in json.loads(sample.read_text(encoding="utf-8"))["core"].items()} if sample.exists() else {}
        )
        if gold.exists():
            self.policies |= {row["policy_number"]: row["policy"] for row in json.loads(gold.read_text(encoding="utf-8"))}

    def answer(self, operation: str, xml: str) -> tuple[int, str]:
        time.sleep(self.random.uniform(*self.delay))
        with self.lock:
            self.log.append(operation)
            if self.random.random() < self.busy_rate:
                return self.fault("SYSTEM_BUSY", "Core is busy, try again")
            if operation == "Login":
                token = uuid.uuid4().hex
                self.sessions[token] = 0
                return self.reply(operation, {"SessionToken": token})
            token = tag(xml, "SessionToken")
            if token not in self.sessions or self.sessions[token] >= self.calls_per_session:
                self.sessions.pop(token, None)
                return self.fault("SESSION_EXPIRED", "Log in again")
            self.sessions[token] += 1
            if operation == "GetPolicy":
                number = tag(xml, "PolicyNumber")
                facts = self.policies.get(number)
                if not facts:
                    return self.fault("POLICY_NOT_FOUND", number)
                names = {
                    "plan": "Plan",
                    "memberName": "MemberName",
                    "age": "Age",
                    "gender": "Gender",
                    "dateOfBirth": "DateOfBirth",
                    "sumInsured": "SumInsured",
                    "firstPolicyStartDate": "FirstPolicyStartDate",
                }
                return self.reply(operation, {"PolicyNumber": number} | {names[key]: value for key, value in facts.items() if key in names})
            if operation == "SubmitClaimDecision":
                request_id = tag(xml, "RequestId")
                if request_id not in self.requests:
                    record = {
                        "ReferenceNumber": f"CORE-{len(self.requests) + 1:06d}",
                        "Status": "ACCEPTED",
                        "PayableAmount": tag(xml, "PayableAmount"),
                        "Decision": tag(xml, "Decision"),
                    }
                    self.requests[request_id] = self.decisions[tag(xml, "ClaimId")] = record
                return self.reply(operation, self.requests[request_id])
            if operation == "GetClaimStatus":
                record = self.decisions.get(tag(xml, "ClaimId"))
                return self.reply(operation, record) if record else self.fault("CLAIM_NOT_FOUND", tag(xml, "ClaimId"))
            return self.fault("INVALID_REQUEST", operation)

    @staticmethod
    def reply(operation: str, values: dict) -> tuple[int, str]:
        body = "".join(f"<c:{key}>{escape(str(value))}</c:{key}>" for key, value in values.items())
        return (
            200,
            f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/" xmlns:c="http://starrhealth.example/core/v1"><s:Body><c:{operation}Response>{body}</c:{operation}Response></s:Body></s:Envelope>',
        )

    @staticmethod
    def fault(code: str, message: str) -> tuple[int, str]:
        return (
            500,
            f'<s:Envelope xmlns:s="http://schemas.xmlsoap.org/soap/envelope/"><s:Body><s:Fault><faultcode>{code}</faultcode><faultstring>{escape(message)}</faultstring></s:Fault></s:Body></s:Envelope>',
        )


def serve(core: Core, host: str, port: int) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            body = self.rfile.read(int(self.headers.get("Content-Length", 0))).decode()
            status, xml = core.answer(self.headers.get("SOAPAction", "").strip('"'), body)
            data = xml.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/xml; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def log_message(self, *_: object) -> None:
            pass

    return ThreadingHTTPServer((host, port), Handler)


if __name__ == "__main__":
    slow = float(os.environ.get("MOCK_CORE_DELAY", "2")), float(os.environ.get("MOCK_CORE_DELAY_MAX", "6"))
    server = serve(Core(delay=slow), os.environ.get("MOCK_CORE_HOST", "127.0.0.1"), int(os.environ.get("MOCK_CORE_PORT", "8090")))
    print(f"Mock SOAP core on port {server.server_port}", flush=True)
    server.serve_forever()
