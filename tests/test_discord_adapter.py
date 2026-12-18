from __future__ import annotations

import asyncio
from types import SimpleNamespace

from linkcleaner.adapters.discord_adapter import DiscordAdapter, _format_cleaned_links
from linkcleaner.config import DiscordConfig
from linkcleaner.health import HealthState


def test_event_handlers_use_discord_expected_names() -> None:
    adapter = DiscordAdapter(
        DiscordConfig(token="test-token"),
        HealthState({"discord": True}, "test"),
    )
    client = adapter._client

    for name in (
        "on_connect",
        "on_ready",
        "on_guild_join",
        "on_guild_remove",
        "on_disconnect",
        "on_resumed",
        "on_message",
    ):
        callback = getattr(client, name)
        assert callback.__name__ == name


class FakeMessage:
    def __init__(self, content: str) -> None:
        self.content = content
        self.id = 123
        self.guild = SimpleNamespace(id=789)
        self.author = SimpleNamespace(bot=False, display_name="User")
        self.channel = SimpleNamespace(id=456)
        self.reply_content: str | None = None

    async def reply(self, content: str, **kwargs: object) -> None:
        self.reply_content = content


def test_on_message_replies_with_cleaned_link() -> None:
    adapter = DiscordAdapter(
        DiscordConfig(token="test-token"),
        HealthState({"discord": True}, "test"),
    )
    message = FakeMessage("Watch https://youtu.be/ABC?si=tracking")

    asyncio.run(adapter.on_message(message))  # type: ignore[arg-type]

    assert message.reply_content == "- https://youtu.be/ABC"


def test_on_message_uses_custom_reply_header() -> None:
    adapter = DiscordAdapter(
        DiscordConfig(token="test-token", reply_header="f*ck tracking 😊"),
        HealthState({"discord": True}, "test"),
    )
    message = FakeMessage("Watch https://youtu.be/ABC?si=tracking")

    asyncio.run(adapter.on_message(message))  # type: ignore[arg-type]

    assert message.reply_content == "f*ck tracking 😊\n- https://youtu.be/ABC"


def test_cleaned_link_reply_is_short_and_mention_safe() -> None:
    body = _format_cleaned_links(("https://youtu.be/ABC",))
    assert body == "- https://youtu.be/ABC"
    assert _format_cleaned_links(("https://youtu.be/ABC",), "Heads up") == (
        "Heads up\n- https://youtu.be/ABC"
    )
