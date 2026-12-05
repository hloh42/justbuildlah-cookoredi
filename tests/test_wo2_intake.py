"""WO-2 unit tests for voice/audio/text intake, structured criteria, and ticket endpoints."""
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.intake import TicketDraft, intake
from main import app

client = TestClient(app)


def _mock_valid_interaction(tokens: int = 412):
    return SimpleNamespace(
        id="inter_tw_1",
        status="completed",
        output_text=(
            '{"title": "Add PayNow bill splitter", '
            '"summary": "Split SG bills with tax and generate PayNow QR + WhatsApp links.", '
            '"criteria": ['
            '"split_and_paynow applies 10% service charge and 9% GST and shares sum to exact total.", '
            '"Each person gets a valid EMVCo PayNow payload ending with a 4-char CRC16 checksum.", '
            '"Each contact gets a wa.me WhatsApp link containing their SGD amount and reference."'
            '], '
            '"needs_clarification": null}'
        ),
        usage=SimpleNamespace(total_tokens=tokens),
    )


def test_intake_audio_sends_inline_base64_and_response_format():
    mock_client = MagicMock()
    mock_client.interactions.create.return_value = _mock_valid_interaction(520)

    ticket = intake(
        client=mock_client,
        audio_bytes=b"FAKE_WEBM_AUDIO",
        mime="audio/webm;codecs=opus",
        text=None,
        source="web",
        reply_to="web",
        repo_context="demo_lib/bill_splitter.py: calculate_sg_total, crc16_ccitt, build_whatsapp_link",
    )

    assert ticket.state == "planned"
    assert len(ticket.criteria) == 3
    assert ticket.tokens_used == 520
    kwargs = mock_client.interactions.create.call_args.kwargs
    assert kwargs["model"] == "gemini-4-hydrogen"
    assert kwargs["response_format"]["mime_type"] == "application/json"
    assert any(
        b.get("type") == "audio" and b.get("mime_type") == "audio/webm;codecs=opus"
        for b in kwargs["input"]
    )


def test_intake_retries_once_on_invalid_json():
    mock_client = MagicMock()
    bad = SimpleNamespace(id="bad1", status="completed", output_text="not json", usage=None)
    mock_client.interactions.create.side_effect = [bad, _mock_valid_interaction(300)]

    ticket = intake(
        client=mock_client,
        audio_bytes=None,
        mime=None,
        text="Add PayNow bill splitter",
        source="web",
        reply_to="web",
        repo_context="demo_lib/bill_splitter.py",
    )
    assert mock_client.interactions.create.call_count == 2
    assert len(ticket.criteria) == 3


def test_post_tickets_enforces_passcode_and_limits(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "secret123")

    # 401 without passcode
    r401 = client.post("/api/tickets", data={"text": "Add slugify"})
    assert r401.status_code == 401

    # 413 on >5MB audio
    big_audio = b"0" * (5 * 1024 * 1024 + 1)
    r413_audio = client.post(
        "/api/tickets",
        headers={"X-Passcode": "secret123"},
        files={"audio": ("note.webm", big_audio, "audio/webm")},
    )
    assert r413_audio.status_code == 413

    # 413 on >1000 chars text
    r413_text = client.post(
        "/api/tickets",
        headers={"X-Passcode": "secret123"},
        data={"text": "x" * 1001},
    )
    assert r413_text.status_code == 413


def test_post_get_and_patch_ticket_lifecycle(monkeypatch):
    monkeypatch.setenv("APP_PASSCODE", "secret123")
    mock_client = MagicMock()
    mock_client.interactions.create.return_value = _mock_valid_interaction(615)
    monkeypatch.setattr("main.get_genai_client", lambda: mock_client)
    monkeypatch.setattr("app.intake.load_repo_context", lambda _url: "demo_lib/bill_splitter.py")

    r_create = client.post(
        "/api/tickets",
        headers={"X-Passcode": "secret123"},
        data={"text": "Split bill with PayNow QR and WhatsApp links", "auto_cook": "false"},
    )
    assert r_create.status_code == 200
    body = r_create.json()
    tid = body["id"]
    assert body["state"] == "planned"
    assert len(body["criteria"]) == 3
    assert body["tokens_used"] == 615

    r_get = client.get(f"/api/tickets/{tid}")
    assert r_get.status_code == 200
    assert r_get.json()["id"] == tid

    new_criteria = ["Criterion A", "Criterion B", "Criterion C"]
    r_patch = client.patch(
        f"/api/tickets/{tid}",
        headers={"X-Passcode": "secret123"},
        json={"criteria": new_criteria},
    )
    assert r_patch.status_code == 200
    assert r_patch.json()["criteria"] == new_criteria
