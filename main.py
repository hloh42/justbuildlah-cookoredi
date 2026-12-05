"""Cook Oredi? — FastAPI entrypoint."""
from __future__ import annotations

import hmac
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

load_dotenv(Path(__file__).resolve().parent / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"

app = FastAPI(title="Cook Oredi?", version="0.1.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def require_passcode(x_passcode: str | None = Header(default=None, alias="X-Passcode")) -> None:
    expected = os.environ.get("APP_PASSCODE", "")
    if not expected or not x_passcode or not hmac.compare_digest(x_passcode, expected):
        raise HTTPException(status_code=401, detail="Who you? Need passcode.")


@app.get("/healthz")
@app.get("/health")
def healthz() -> dict[str, bool]:
    return {"ok": True}


@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html", media_type="text/html")


@app.post("/api/passcode-check")
def passcode_check(_: None = Depends(require_passcode)) -> dict[str, bool]:
    return {"ok": True}
