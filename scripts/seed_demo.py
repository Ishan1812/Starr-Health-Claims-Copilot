"""Fill the workbench by running real files through the full pipeline. Nothing is inserted pre-computed.

python scripts/seed_demo.py               the five fictitious packs in samples/ (policy facts from the mock core)
python scripts/seed_demo.py --pack DIR    claims from the unpacked claims pack (policy facts from the configured core)
"""

from __future__ import annotations

import argparse
import json
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from backend.config import get_settings
from backend.db import SessionLocal, ensure_schema
from backend.repository import find_claim_by_claim_id
from backend.services.processor import enqueue_claim, process_claim
from backend.services.storage import put_file
from backend.services.types import ClaimFile


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--pack", type=Path, help="folder of the unpacked claims pack")
    parser.add_argument("--limit", type=int, default=60)
    options = parser.parse_args()
    ensure_schema()
    if options.pack:
        rows = json.loads((options.pack / "claims_index.json").read_text(encoding="utf-8"))
        folder = options.pack / "claims"
    else:
        from scripts.mock_core import Core, serve

        server = serve(Core(), "127.0.0.1", 0)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        settings = get_settings()
        settings.core_url, settings.core_username, settings.core_password = f"http://127.0.0.1:{server.server_port}", "demo", "demo"
        rows = json.loads((ROOT / "samples" / "index.json").read_text(encoding="utf-8"))["claims"]
        folder = ROOT / "samples"
    for row in rows[: options.limit]:
        files = []
        with SessionLocal() as session:
            for name in row["files"]:
                data = (folder / row["claim_id"] / name).read_bytes()
                files.append(ClaimFile(name, "application/octet-stream", storage_key=put_file(session, data)))
        claim_pk = enqueue_claim(row["claim_id"], row["policy_number"], files, True, is_demo=not options.pack)
        if claim_pk is not None:
            process_claim(claim_pk)
        with SessionLocal() as session:
            claim = find_claim_by_claim_id(session, row["claim_id"])
            print(
                f"{claim.claim_id}: {claim.status} {claim.decision or claim.error} {claim.payable_amount if claim.payable_amount is not None else ''}",
                flush=True,
            )


if __name__ == "__main__":
    main()
