"""Out-of-band notifications (Webhook / Slack / Telegram) for Lights-Out Dark Factory events."""
from __future__ import annotations

import os
import threading

import httpx

from app.models import Ticket


def _send_sync(ticket: Ticket, event: str) -> None:
    webhook_url = os.environ.get("NOTIFY_WEBHOOK_URL", "").strip()
    tg_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    public_url = os.environ.get("PUBLIC_BASE_URL", "https://cook-oredi-432615502002.asia-southeast1.run.app").rstrip("/")

    pct_summary = (
        " · ".join(f"C{s.index}:{int(round(s.prob * 100))}%" for s in ticket.scores)
        if ticket.scores
        else "no scores"
    )
    headline = f"[Cook Oredi #{ticket.id}] {event.upper()}: {ticket.title} ({pct_summary})"
    if ticket.pr_url:
        headline += f"\nPR: {ticket.pr_url}"
    elif ticket.failure_reason:
        headline += f"\nReason: {ticket.failure_reason}"
    headline += f"\nOpen: {public_url}/#ticket={ticket.id}"

    if webhook_url:
        try:
            with httpx.Client(timeout=5.0) as http:
                http.post(
                    webhook_url,
                    json={
                        "text": headline,
                        "event": event,
                        "ticket_id": ticket.id,
                        "state": ticket.state.value,
                        "title": ticket.title,
                        "pr_url": ticket.pr_url,
                        "failure_reason": ticket.failure_reason,
                    },
                )
        except Exception:
            pass

    if tg_token and tg_chat:
        try:
            with httpx.Client(timeout=5.0) as http:
                http.post(
                    f"https://api.telegram.org/bot{tg_token}/sendMessage",
                    json={"chat_id": tg_chat, "text": headline},
                )
        except Exception:
            pass


def notify_ticket_event(ticket: Ticket, event: str) -> None:
    """Fire-and-forget out-of-band notification when configured; safe no-op otherwise."""
    if ticket.recorded_demo:
        return
    if not (os.environ.get("NOTIFY_WEBHOOK_URL") or os.environ.get("TELEGRAM_BOT_TOKEN")):
        return
    threading.Thread(target=_send_sync, args=(ticket.model_copy(deep=True), event), daemon=True).start()
