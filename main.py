"""Cook Oredi? — FastAPI entrypoint (Glass-Box Dark Software Factory Mission Control)."""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import hmac
import os
from pathlib import Path

from dotenv import load_dotenv
from typing import Literal
from fastapi import Depends, FastAPI, File, Form, Header, HTTPException, Query, UploadFile
from fastapi.responses import FileResponse, PlainTextResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from app.builder import load_builder_prompt, make_genai_client
from app.checker import (
    get_last_verifier_steps,
    load_checker_prompt,
    load_holdout_prompt,
    verify_diff_locally,
)
from app.coms import ComsBus
from app.demos import get_recorded_demos
from app.harness import (
    accept_ticket,
    advance_ticket,
    cancel_ticket,
    reject_ticket,
    run_factory_tick,
    start_cooking,
)
from app.intake import (
    intake,
    list_repo_candidate_files,
    load_repo_context_bundle,
    load_ticket_writer_prompt,
)
from app.planner import load_planner_prompt, plan_and_gate_intake
from app.models import Ticket, TicketState, TimelineEvent
from app.policy import AVAILABLE_MODELS, ProductPolicy, allowed_repos, get_policy, set_policy
from app.store import (
    BUDGET_LEDGER,
    WORKER_HEARTBEAT,
    active_build_count,
    estimated_spend_usd,
    get_ticket,
    list_tickets,
    load_persisted_state,
    queued_tickets,
    save_ticket,
    total_tokens_spent,
)

load_dotenv(Path(__file__).resolve().parent / ".env")

STATIC_DIR = Path(__file__).resolve().parent / "static"
MAX_AUDIO_BYTES = 5 * 1024 * 1024
MAX_TEXT_CHARS = 1000


async def _factory_worker_loop(stop_event: asyncio.Event) -> None:
    interval = float(os.environ.get("FACTORY_POLL_SECONDS", "5.0"))
    while not stop_event.is_set():
        try:
            pol = get_policy()
            if os.environ.get("GEMINI_API_KEY") or pol.llm_provider != "gemini":
                client = get_optional_genai_client()
                await asyncio.to_thread(run_factory_tick, client)
        except Exception:
            pass
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=interval)
        except asyncio.TimeoutError:
            continue


@asynccontextmanager
async def lifespan(_app: FastAPI):
    os.environ.setdefault(
        "FACTORY_STATE_FILE",
        str(Path(__file__).resolve().parent / "data" / "factory_state.json"),
    )
    load_persisted_state()
    stop_event = asyncio.Event()
    worker_task: asyncio.Task | None = None
    if os.environ.get("DISABLE_FACTORY_WORKER", "") != "1":
        worker_task = asyncio.create_task(_factory_worker_loop(stop_event))
    try:
        yield
    finally:
        stop_event.set()
        if worker_task is not None:
            worker_task.cancel()


app = FastAPI(title="Cook Oredi?", version="0.6.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


def get_genai_client():
    return make_genai_client()


def get_optional_genai_client():
    pol = get_policy()
    needs_gemini = (pol.llm_provider == "gemini") or (pol.worker_backend == "gemini_sandbox")
    if not needs_gemini:
        return None
    return get_genai_client()


def require_passcode(x_passcode: str | None = Header(default=None, alias="X-Passcode")) -> None:
    expected = os.environ.get("APP_PASSCODE", "")
    if not expected or not x_passcode or not hmac.compare_digest(x_passcode, expected):
        raise HTTPException(status_code=401, detail="Who you? Need passcode.")


class UpdateCriteriaBody(BaseModel):
    criteria: list[str] = Field(..., min_length=3, max_length=3)


class ApproveBudgetBody(BaseModel):
    mode: Literal["step_gated", "lights_out"] = "step_gated"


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
    return get_recorded_demos()


@app.get("/api/prompts/defaults")
def read_prompt_defaults() -> dict:
    """Return built-in role system prompts, available model catalog, and repo allowlist."""
    return {
        "prompts": {
            "planner": load_planner_prompt(),
            "ticket_writer": load_ticket_writer_prompt(),
            "managed_builder": load_builder_prompt(),
            "holdout_qa": load_holdout_prompt(),
            "checker": load_checker_prompt(),
        },
        "models": AVAILABLE_MODELS,
        "allowed_repos": sorted(allowed_repos()),
    }


@app.get("/api/context/files")
def inspect_repo_context(repo_url: str | None = Query(default=None)) -> dict:
    """List candidate source files in the target repo and preview the assembled context payload."""
    policy = get_policy()
    target_repo = (repo_url or policy.repo_url).strip().rstrip("/")
    if target_repo not in allowed_repos():
        raise HTTPException(status_code=400, detail=f"Repo '{target_repo}' is not in ALLOWED_REPOS.")
    files = list_repo_candidate_files(target_repo)
    ctx_body, included = load_repo_context_bundle(
        target_repo,
        selected_files=policy.selected_context_files or None,
        max_chars=policy.max_context_chars,
    )
    assembled = f"Product focus: {policy.product_focus}\nProduct rules: {policy.rules}"
    if policy.custom_context and policy.custom_context.strip():
        assembled += f"\nCustom operator context:\n{policy.custom_context.strip()}"
    assembled += f"\nRepository: {target_repo}\nExisting code context:\n{ctx_body}"
    return {
        "repo_url": target_repo,
        "files": files,
        "included_files": included,
        "char_count": len(assembled),
        "estimated_tokens": max(1, len(assembled) // 4),
        "assembled_preview": assembled,
    }


@app.get("/api/policy", response_model=ProductPolicy)
def read_policy() -> ProductPolicy:
    return get_policy()


@app.put("/api/policy", response_model=ProductPolicy)
def update_policy(body: ProductPolicy, _: None = Depends(require_passcode)) -> ProductPolicy:
    return set_policy(body)


@app.get("/api/factory/status")
def factory_status() -> dict:
    policy = get_policy()
    return {
        "active_builds": active_build_count(),
        "queued_orders": len(queued_tickets()),
        "total_orders": len(list_tickets()),
        "total_tokens": total_tokens_spent(),
        "tokens_by_role": dict(BUDGET_LEDGER),
        "estimated_spend_usd": estimated_spend_usd(),
        "max_budget_usd": policy.max_budget_usd,
        "worker_ticks": int(WORKER_HEARTBEAT.get("ticks", 0)),
        "last_tick_at": float(WORKER_HEARTBEAT.get("last_tick_at", 0.0)),
        "provider": {
            "llm_provider": policy.llm_provider,
            "worker_backend": policy.worker_backend,
            "local_agent_cmd": policy.local_agent_cmd,
            "use_planner_decider": policy.use_planner_decider,
        },
        "models": {
            "planner": policy.planner_model,
            "intake": policy.intake_model,
            "builder": policy.builder_agent,
            "holdout": policy.holdout_model,
            "checker": policy.checker_model,
        },
        "queue_when_busy": policy.queue_when_busy,
        "holdout_checks": policy.holdout_checks,
        "auto_open_pr": policy.auto_open_pr,
    }


@app.get("/api/tickets", response_model=list[Ticket])
def get_all_tickets() -> list[Ticket]:
    return list_tickets()


@app.post("/api/tickets", response_model=Ticket)
async def create_ticket(
    audio: UploadFile | None = File(default=None),
    text: str | None = Form(default=None),
    auto_cook: bool = Form(default=True),
    sabotage_c3: bool = Form(default=False),
    enqueue: bool | None = Form(default=None),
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
        client = get_optional_genai_client()
        pol = get_policy()
        if pol.use_planner_decider:
            ticket = await asyncio.to_thread(
                plan_and_gate_intake,
                client=client,
                audio_bytes=audio_bytes,
                mime=mime,
                text=text,
                source="web",
                reply_to="web",
                auto_cook=auto_cook,
                sabotage_c3=sabotage_c3,
            )
        else:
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

    needs_budget_signoff = bool(pol.use_planner_decider and pol.require_budget_approval)
    can_cook = auto_cook and not ticket.needs_clarification and (ticket.plan_approved is not False) and not needs_budget_signoff
    if can_cook:
        ticket, err_code, err_msg = await asyncio.to_thread(start_cooking, ticket, client, enqueue)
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
            client = get_optional_genai_client()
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
    ticket.needs_clarification = None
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
    if ticket.budget_proposal and ticket.budget_proposal.get("approval_mode") == "pending":
        ticket.budget_proposal["approval_mode"] = "step_gated"
        ComsBus(ticket.id).write_json("00_proposal.json", ticket.budget_proposal)
        save_ticket(ticket)
    client = get_optional_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(start_cooking, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/approve-budget", response_model=Ticket)
async def approve_budget(
    ticket_id: str,
    body: ApproveBudgetBody,
    _: None = Depends(require_passcode),
) -> Ticket:
    """Phase 0 Budget Sign-Off (`go` step_gated vs `go --auto` lights_out)."""
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    if ticket.state != TicketState.planned:
        raise HTTPException(status_code=409, detail=f"Ticket is already in '{ticket.state.value}'.")
    ticket.lights_out = body.mode == "lights_out"
    if ticket.budget_proposal is not None:
        ticket.budget_proposal["approval_mode"] = body.mode
        ComsBus(ticket.id).write_json("00_proposal.json", ticket.budget_proposal)
    mode_tag = "Go --auto (lights-out)" if ticket.lights_out else "Go (step-gated)"
    ticket.timeline.append(
        TimelineEvent(state=ticket.state.value, message=f"Owner signed off budget: {mode_tag}.")
    )
    save_ticket(ticket)
    client = get_optional_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(start_cooking, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.get("/api/tickets/{ticket_id}/coms")
def list_ticket_coms(ticket_id: str) -> dict:
    """Inspect `.factory/coms/` disk handoff artifacts for this ticket."""
    return {"ticket_id": ticket_id, "artifacts": ComsBus(ticket_id).list_artifacts()}


@app.post("/api/tickets/{ticket_id}/accept", response_model=Ticket)
async def accept_order(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_optional_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(accept_ticket, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/cancel", response_model=Ticket)
async def cancel_order(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_optional_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(cancel_ticket, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/reject", response_model=Ticket)
async def reject_order(ticket_id: str, _: None = Depends(require_passcode)) -> Ticket:
    ticket = get_ticket(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail="Order not found.")
    client = get_optional_genai_client()
    ticket, err_code, err_msg = await asyncio.to_thread(reject_ticket, ticket, client)
    if err_code:
        raise HTTPException(status_code=err_code, detail=err_msg)
    return ticket


@app.post("/api/tickets/{ticket_id}/verify")
async def live_reverify_patch(ticket_id: str) -> dict:
    """Zero-token live verification: clone target repo, apply ticket diff, and run pytest -vv."""
    import time as _time

    target: Ticket | None = None
    for demo in get_recorded_demos():
        if demo.id == ticket_id:
            target = demo
            break
    if target is None:
        target = get_ticket(ticket_id)
    if target is None or not target.diff:
        raise HTTPException(status_code=404, detail="No patch available to verify on this ticket.")

    def _run_verbose() -> dict:
        t0 = _time.time()
        pol = get_policy()
        saved_args = pol.pytest_args
        try:
            pol.pytest_args = "-vv"
            set_policy(pol, persist=False)
            code, out = verify_diff_locally(target.repo_url, target.diff)
            steps = [s.model_dump() for s in get_last_verifier_steps()]
        finally:
            pol.pytest_args = saved_args
            set_policy(pol, persist=False)
        return {
            "ok": code == 0,
            "exit_code": code,
            "elapsed_s": round(_time.time() - t0, 2),
            "output": out,
            "steps": steps,
        }

    return await asyncio.to_thread(_run_verbose)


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
