import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
processes = [
    subprocess.Popen([sys.executable, "-m", "uvicorn", "backend.main:app", "--reload", "--port", "8000"], cwd=ROOT),
    subprocess.Popen(["npm", "run", "dev:frontend"], cwd=ROOT),
]
print("FastAPI: http://localhost:8000/api/docs")
print("Workbench: http://localhost:3000")
try:
    while True:
        time.sleep(1)
        if any(process.poll() is not None for process in processes):
            break
except KeyboardInterrupt:
    pass
finally:
    for process in processes:
        if process.poll() is None:
            process.send_signal(signal.SIGTERM)
