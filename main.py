"""Cook Oredi? — FastAPI entrypoint (hands-off voice-to-verified-PR software factory)."""
from __future__ import annotations

import asyncio
import hmac
import os
from pathlib import Path

from dotenv import load_dotenv
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.builder import make_genai_client
from app.demos import get_recorded_demos
from app.harness import accept_ticket, advance_ticket, reject_ticket, start_cooking
from app.intake import intake
from app.models import Ticket, TicketState, TimelineEvent
from app.policy import ProductPolicy, get_policy, set_policy
from app.store import get_ticket, save_ticket

load_dotenv(Path(__file__).resolve().parent / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 1000

app = FastAPI(title="Cook Oredi?", version="0.4.0")
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def get_genai_client():
    return make_genai_client()


def require_passcode(x_passcode: str | None = Header(default=None, alias="X-Passcode")) -> None:
    expected = os.environ.get("APP_PASSCODE", "")
    if not expected or not x_passcode or not hmac.compare_digest(x_passcode, expected):
        raise HTTPException(status_code=401, detail="Who you? Need passcode.")


class UpdateCriteriaBody(BaseModel):
    criteria: list[str] = Field(..., min_length=3, max_length=3)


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


@app.get("/api/demos", response_model=list[Ticket])
def list_recorded_demos() -> list[Ticket]:
    """Read-only recorded runs accessible without passcode."""
    return get_recorded_demos()


@app.get("/api/policy", response_model=ProductPolicy)
def read_policy() -> ProductPolicy:
    """Return the active Product Owner policy governing all autonomous agent loops."""
    return get_policy()


@app.put("/api/policy", response_model=ProductPolicy)
def update_policy(body: ProductPolicy, _: None = Depends(require_passcode)) -> ProductPolicy:
    """Update the Product Owner policy that governs every future agent loop."""
    return set_policy(body)


@app.post("/api/tickets", response_model=Ticket)
async def create_ticket(
    audio: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    auto_cook: bool = Form(default=True),
    sabotage_c3: bool = Form(default=False),
    _: None = Depends(require_passcode),
) -> Ticket:
    audio_bytes: bytes | None = None
    mime: str | None = None

    if audio is not None:
        audio_bytes = await audio.read()
        if len(audio_bytes) > MAX_AUDIO_BYTES:
            raise HTTPException(status_code=413, detail="Voice note too big (max 5 MB / 60 s).")
        mime = audio.content_type or "audio/webm"

    if text is not None and len(text) > MAX_TEXT_CHARS:
        raise HTTPException(status_code=413, detail="Order text too long (max 1,000 characters).")

    if not audio_bytes and not (text and text.strip()):
        raise HTTPException(status_code=400, detail="Record a voice note, upload audio, or type your order.")

    try:
        client = get_genai_client()
        ticket = await asyncio.to_thread(
            intake,
            client=client,
            audio_bytes=audio_bytes,
            mime=mime,
            text=text,
            source="web",
            reply_to="web",
            auto_cook=auto_cook,
            sabotage_c3=sabotage_c3,
        )
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(
            status_code=502,
            detail=f"Uncle couldn't hear that clearly — please try again. ({type(exc).__name__})",
        ) from exc

    save_ticket(ticket)

    if auto_cook:
        ticket, err_code, err_msg = await asyncio.to_thread(start_cooking, ticket, client)
        if err_code:
            raise HTTPException(status_code=err_code, detail=err_msg)

    return ticket


@app.get("/api/tickets/{ticket_id}", response_model=Ticket)
async def fetch_ticket(ticket_id: str) -> Ticket:
    for demo in get_recorded_demos():
        if demo.id == ticket_id:
            return demo

    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")

    if ticket.state in (TicketState.building, TicketState.waiting_for_pr_merge):
        try:
            client = get_genai_client()
            ticket = await asyncio.to_thread(advance_ticket, ticket, client)
        except Exception as exc:
            ticket.timeline.append(
                TimelineEvent(state=ticket.state.value, message=f"Poll notice: {type(exc).__name__}")
            )
            save_ticket(ticket)
    return ticket


@app.patch("/api/tickets/{ticket_id}", response_model=Ticket)
def update_ticket_criteria(
    ticket_id: str,
    body: UpdateCriteriaBody,
    _: None = Depends(require_passcode),
) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if ticket.state != TicketState.planned:
        raise HTTPException(status_code=409, detail="Order already in the kitchen — criteria are locked.")
    cleaned = [c.strip() for c in body.criteria]
    if any(not c for c in cleaned):
        raise HTTPException(status_code=400, detail="All 3 criteria must be non-empty.")
    ticket.criteria = cleaned
    ticket.timeline.append(
        TimelineEvent(state=ticket.state.value, message="Owner updated the 3 criteria.")
    )
    save_ticket(ticket)
    return ticket


@app.post("/api/tickets/{ticket_id}/run", response_model=Ticket)
async def run_ticket(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(start_cooking, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/accept", response_model=Ticket)
async def accept_order(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(accept_ticket, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/reject", response_model=Ticket)
async def reject_order(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(reject_ticket, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.get("/api/tickets/{ticket_id}/patch")
def download_patch(ticket_id: str) -> PlainTextResponse:
    for demo in get_recorded_demos():
        if demo.id == ticket_id and demo.diff:
            return PlainTextResponse(
                demo.diff,
                headers={"Content-Disposition": f'attachment; filename="ticket-{ticket_id}.patch"'},
            )
    ticket = get_ticket(ticket_id)
    if ticket is None or not ticket.diff:
        raise HTTPException(status_code=404, detail="No patch available for this order.")
    return PlainTextResponse(
        ticket.diff,
        headers={"Content-Disposition": f'attachment; filename="ticket-{ticket_id}.patch"'},
    )
