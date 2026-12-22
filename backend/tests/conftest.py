import os
import sys
import tempfile
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(ROOT))

from scripts.mock_core import Core, serve

# One mock core serves the whole run: short sessions and frequent busy faults, so every test exercises recovery.
CORE = Core(delay=(0, 0.01), busy_rate=0.15, calls_per_session=4)
SERVER = serve(CORE, "127.0.0.1", 0)
threading.Thread(target=SERVER.serve_forever, daemon=True).start()

os.environ.update(
    DATABASE_URL=f"sqlite:///{tempfile.mkdtemp(prefix='starr-test-')}/test.db",
    CORE_URL=f"http://127.0.0.1:{SERVER.server_port}",
    CORE_USERNAME="sandbox",
    CORE_PASSWORD="test",
    EVAL_HOOK_ENABLED="true",
    ALLOW_LOCAL_FILES="true",
    OCR_LANGUAGES="eng+hin",
    AZURE_DI_ENDPOINT="",
    AZURE_DI_KEY="",
    FOUNDRY_BASE_URL="",
    FOUNDRY_API_KEY="",
    VERCEL="",
)
