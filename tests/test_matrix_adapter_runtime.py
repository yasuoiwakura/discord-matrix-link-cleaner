from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

from nio import RoomMessageText

from linkcleaner.adapters.matrix_adapter import MatrixAdapter
from linkcleaner.config import Action, MatrixConfig
from linkcleaner.health import HealthState


class FakeMatrixClient:
    user_id = "@bot:example.org"

    def __init__(self) -> None:
        self.sent: list[dict[str, Any]] = []
        self.redacted: list[dict[str, Any]] = []

    async def room_send(self, **kwargs: Any) -> object:
        self.sent.append(kwargs)
        return object()

    async def room_redact(self, **kwargs: Any) -> object:
        self.redacted.append(kwargs)
        return object()

    async def close(self) -> None:
        return None


def _adapter(action: Action = Action.REPLY) -> MatrixAdapter:
    adapter = MatrixAdapter(
        MatrixConfig(
            homeserver="https://matrix.example.org",
            user="@bot:example.org",
            access_token="test-token",
            action=action,
        ),
        HealthState({"matrix": True}, "test"),
    )
    adapter._client = FakeMatrixClient()  # type: ignore[assignment]
    adapter._initial_sync = False
    return adapter


def _event(
    body: str,
    *,
    sender: str = "@user:example.org",
    timestamp: int = 1_000_000,
    content: dict[str, Any] | None = None,
) -> RoomMessageText:
    message_content: dict[str, Any] = {"msgtype": "m.text", "body": body}
    if content:
        message_content.update(content)
    source = {
        "event_id": "$event:example.org",
        "sender": sender,
        "origin_server_ts": timestamp,
        "type": "m.room.message",
        "content": message_content,
    }
    return RoomMessageText(source, body, None, None)


def _room() -> SimpleNamespace:
    return SimpleNamespace(room_id="!room:example.org")


def test_reply_lists_cleaned_links_and_targets_event() -> None:
    adapter = _adapter()
    fake = adapter._client

    asyncio.run(adapter._on_message(_room(), _event("Watch https://youtu.be/ABC?si=X")))

    assert len(fake.sent) == 1  # type: ignore[attr-defined]
    content = fake.sent[0]["content"]  # type: ignore[attr-defined]
    assert content["msgtype"] == "m.notice"
    assert content["body"] == "Cleaned YouTube link:\n- https://youtu.be/ABC"
    assert content["m.relates_to"]["m.in_reply_to"]["event_id"] == "$event:example.org"


def test_own_and_edited_events_are_ignored() -> None:
    adapter = _adapter()
    fake = adapter._client

    asyncio.run(
        adapter._on_message(
            _room(),
            _event("https://youtu.be/OWN?si=X", sender="@bot:example.org"),
        )
    )
    asyncio.run(
        adapter._on_message(
            _room(),
            _event(
                "https://youtu.be/EDIT?si=X",
                content={
                    "m.new_content": {"msgtype": "m.text", "body": "edited"},
                    "m.relates_to": {"rel_type": "m.replace"},
                },
            ),
        )
    )

    assert fake.sent == []  # type: ignore[attr-defined]


def test_initial_sync_skips_events_from_before_start() -> None:
    adapter = _adapter()
    adapter._initial_sync = True
    adapter._started_at_ms = 2_000_000
    fake = adapter._client

    asyncio.run(
        adapter._on_message(_room(), _event("https://youtu.be/OLD?si=X", timestamp=1_999_999))
    )
    assert fake.sent == []  # type: ignore[attr-defined]

    asyncio.run(
        adapter._on_message(_room(), _event("https://youtu.be/NEW?si=X", timestamp=2_000_001))
    )
    assert len(fake.sent) == 1  # type: ignore[attr-defined]


def test_repost_sends_cleaned_copy_before_redacting() -> None:
    adapter = _adapter(Action.REPOST)
    fake = adapter._client
    event = _event(
        "Look https://youtu.be/ABC?si=X",
        content={
            "format": "org.matrix.custom.html",
            "formatted_body": 'Look <a href="https://youtu.be/ABC?si=X">https://youtu.be/ABC?si=X</a>',
        },
    )

    asyncio.run(adapter._on_message(_room(), event))

    assert len(fake.sent) == 1  # type: ignore[attr-defined]
    content = fake.sent[0]["content"]  # type: ignore[attr-defined]
    assert content["body"] == (
        "Original message from @user:example.org:\nLook https://youtu.be/ABC"
    )
    assert "https://youtu.be/ABC?si=X" not in content["formatted_body"]
    assert len(fake.redacted) == 1  # type: ignore[attr-defined]
    assert fake.redacted[0]["event_id"] == "$event:example.org"  # type: ignore[attr-defined]
