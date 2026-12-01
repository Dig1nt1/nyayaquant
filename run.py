"""Cross-platform launcher: python run.py
Checks dependencies, picks a free port, starts the server and opens your browser."""
import importlib
import os
import platform
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

if sys.version_info < (3, 9):
    sys.exit(f"Python 3.9+ needed, you have {platform.python_version()}. Install a newer Python.")

missing = []
for mod, pkg in [("fastapi", "fastapi"), ("uvicorn", "uvicorn"), ("pandas", "pandas"), ("pyarrow", "pyarrow"),
                 ("numpy", "numpy"), ("pydantic", "pydantic")]:
    try:
        importlib.import_module(mod)
    except ImportError:
        missing.append(pkg)
if missing:
    sys.exit(f"Missing packages: {' '.join(missing)}\nRun:  {sys.executable} -m pip install -r requirements.txt")

try:
    import lightgbm  # noqa: F401
except Exception as e:  # macOS without libomp is the usual culprit
    hint = "  On macOS run:  brew install libomp" if platform.system() == "Darwin" else ""
    print(f"[warn] LightGBM unavailable ({type(e).__name__}); using cohort statistics for odds.{hint}")

for f in ["artifacts/cases.parquet", "artifacts/meta.json"]:
    if not (ROOT / f).exists():
        sys.exit(f"{f} is missing. Re-clone the repo (it ships the artifacts) or rebuild with scripts/.")


def free_port(start: int) -> int:
    for p in range(start, start + 50):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            if s.connect_ex(("127.0.0.1", p)) != 0:
                return p
    sys.exit("No free port found between 8000 and 8050.")


port = free_port(int(os.environ.get("PORT", 8000)))
url = f"http://localhost:{port}"


def open_browser():
    import urllib.request
    for _ in range(120):  # data takes ~10-30 s to load
        try:
            urllib.request.urlopen(url + "/api/meta", timeout=1)
            print(f"\n  ✅ NyayaQuant is ready:  {url}\n")
            webbrowser.open(url)
            return
        except Exception:
            time.sleep(1)


print(f"Loading 4.28M cases… (first start takes 10-30 seconds)  →  {url}")
threading.Thread(target=open_browser, daemon=True).start()

import uvicorn  # noqa: E402

uvicorn.run("app.main:app", host="127.0.0.1", port=port, log_level="warning")
