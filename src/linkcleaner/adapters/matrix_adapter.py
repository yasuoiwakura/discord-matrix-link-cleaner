"""Matrix adapter built on matrix-nio.

Matrix, like Discord, does not allow a bot to edit events authored by another
user.  ``m.replace`` edits are only accepted from the original sender.
Moderators may redact foreign events, which the optional "repost" mode uses.
"""

from __future__ import annotations

import asyncio
import html
import logging
import time
import uuid
from typing import Any

from nio import (
    AsyncClient,
    AsyncClientConfig,
    LoginError,
    MatrixRoom,
    RoomMessageText,
    RoomRedactError,
    RoomSendError,
    SyncError,
    SyncResponse,
)

from ..cleaner.youtube import CleanResult, LinkChange, clean_text
from ..config import Action, MatrixConfig
from ..health import HealthState

LOGGER = logging.getLogger(__name__)

_MAX_BACKOFF_SECONDS = 30.0
_REDACTION_REASON = "Replaced by youtube-cleaner with a cleaned YouTube link"


class MatrixAuthenticationError(RuntimeError):
    """Fatal Matrix login/token error."""


class MatrixAdapter:
    name = "matrix"

    def __init__(self, config: MatrixConfig, health: HealthState) -> None:
        self._config = config
        self._health = health
        self._closing = False
        self._initial_sync = True
        self._started_at_ms = int(time.time() * 1000)

        self._client = AsyncClient(
            homeserver=config.homeserver,
            user=config.user,
            device_id=config.device_id or "",
            # An empty store path keeps matrix-nio entirely in memory.  No
            # database or on-disk message state is created.
            store_path="",
            config=AsyncClientConfig(
                encryption_enabled=False,
                store_sync_tokens=False,
                max_limit_exceeded=5,
                max_timeouts=3,
            ),
        )

    async def run(self) -> None:
        try:
            await self._login()
            await self._sync_loop()
        finally:
            self._health.set_ready(self.name, False)
            await self._client.close()

    async def stop(self) -> None:
        self._closing = True
        self._health.set_ready(self.name, False)
        await self._client.close()

    async def _login(self) -> None:
        if self._config.access_token:
            # Token login avoids creating a new Matrix device on every restart.
            self._client.restore_login(
                user_id=self._config.user,
                device_id=self._config.device_id or "",
                access_token=self._config.access_token,
            )
            LOGGER.info("Matrix using access token for %s", self._config.user)
        else:
            if not self._config.device_id:
                LOGGER.warning(
                    "MATRIX_DEVICE_ID is not set; password login may create a new "
                    "device on every restart. Prefer MATRIX_ACCESS_TOKEN."
                )
            response = await self._client.login(
                password=self._config.password,
                device_name=self._config.device_name,
            )
            if isinstance(response, LoginError):
                raise MatrixAuthenticationError(
                    f"Matrix login failed (status={response.status_code})"
                )
            if not self._client.user_id:
                self._client.user_id = self._config.user
            LOGGER.info("Matrix logged in as %s", self._client.user_id or self._config.user)

        self._client.add_event_callback(self._on_message, RoomMessageText)

    async def _sync_loop(self) -> None:
        backoff = 1.0
        first_sync = True

        while not self._closing:
            try:
                response = await self._client.sync(
                    timeout=0 if first_sync else self._config.sync_timeout_ms
                )
                if isinstance(response, SyncError):
                    if response.status_code in {"M_UNKNOWN_TOKEN", "M_MISSING_TOKEN"}:
                        raise MatrixAuthenticationError(
                            f"Matrix sync rejected the token (status={response.status_code})"
                        )
                    raise RuntimeError(f"Matrix sync failed (status={response.status_code})")

                if not isinstance(response, SyncResponse):  # pragma: no cover - defensive
                    raise RuntimeError("Matrix sync returned an unexpected response")

                first_sync = False
                self._initial_sync = False
                self._health.set_ready(self.name, True)
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except MatrixAuthenticationError:
                raise
            except Exception as exc:
                self._health.set_ready(self.name, False)
                LOGGER.warning(
                    "Matrix sync error (%s); retrying in %.1fs",
                    type(exc).__name__,
                    backoff,
                )
                try:
                    await asyncio.sleep(backoff)
                except asyncio.CancelledError:
                    raise
                backoff = min(backoff * 2, _MAX_BACKOFF_SECONDS)

    async def _on_message(self, room: MatrixRoom, event: RoomMessageText) -> None:
        if self._closing:
            return
        if event.sender == self._client.user_id:
            return

        content = event.source.get("content", {}) if event.source else {}
        if not isinstance(content, dict):
            return
        relates_to = content.get("m.relates_to") or {}
        if not isinstance(relates_to, dict):
            relates_to = {}
        if relates_to.get("rel_type") == "m.replace" or "m.new_content" in content:
            # Already-edited events are deliberately ignored; only new
            # messages are processed.
            return

        # A fresh login has no persisted sync token.  Matrix returns a short
        # recent timeline on the first sync; ignore events that predate this
        # process so a restart does not post duplicate corrections for old
        # messages.  No state is persisted.
        timestamp = getattr(event, "server_timestamp", 0) or 0
        if self._initial_sync and (not timestamp or timestamp < self._started_at_ms):
            return

        if not isinstance(event.body, str) or not event.body:
            return

        result = clean_text(event.body)
        if not result.changed:
            return
        if self._config.action is Action.OFF:
            LOGGER.debug("Matrix event %s contains cleanable links; action is off", event.event_id)
            return

        try:
            if self._config.action is Action.REPLY:
                await self._reply_with_cleaned_links(room, event, result)
            elif self._config.action is Action.REPOST:
                await self._repost_cleaned_message(room, event, result, content)
        except Exception as exc:  # matrix-nio returns errors; this covers transport failures
            LOGGER.warning(
                "Matrix: failed to handle event %s in room %s (%s)",
                event.event_id,
                room.room_id,
                type(exc).__name__,
            )

    async def _reply_with_cleaned_links(
        self,
        room: MatrixRoom,
        event: RoomMessageText,
        result: CleanResult,
    ) -> None:
        text, formatted_body = _build_cleaned_reply(result, self._config.reply_header)
        response = await self._client.room_send(
            room_id=room.room_id,
            message_type="m.room.message",
            content={
                "msgtype": "m.notice",
                "body": text,
                "format": "org.matrix.custom.html",
                "formatted_body": formatted_body,
                "m.relates_to": {"m.in_reply_to": {"event_id": event.event_id}},
            },
            tx_id=str(uuid.uuid4()),
        )
        if isinstance(response, RoomSendError):
            LOGGER.warning(
                "Matrix: sending cleaned links for event %s failed (status=%s)",
                event.event_id,
                response.status_code,
            )
            return
        LOGGER.info(
            "Matrix: posted cleaned links for event %s in room %s",
            event.event_id,
            room.room_id,
        )

    async def _repost_cleaned_message(
        self,
        room: MatrixRoom,
        event: RoomMessageText,
        result: CleanResult,
        content: dict[str, Any],
    ) -> None:
        prefix = f"Original message from {event.sender}:\n"
        text = prefix + result.text
        formatted = content.get("formatted_body")
        if isinstance(formatted, str) and formatted:
            formatted_body = (
                f"<strong>Original message from {html.escape(event.sender)}:</strong><br>"
                + _replace_in_formatted_body(formatted, result.changes)
            )
        else:
            formatted_body = "<br>".join(html.escape(line) for line in text.splitlines())

        # Send the cleaned copy first.  Only redact the original after a
        # successful send, so a transient error never loses the message.
        response = await self._client.room_send(
            room_id=room.room_id,
            message_type="m.room.message",
            content={
                "msgtype": "m.text",
                "body": text,
                "format": "org.matrix.custom.html",
                "formatted_body": formatted_body,
            },
            tx_id=str(uuid.uuid4()),
        )
        if isinstance(response, RoomSendError):
            LOGGER.warning(
                "Matrix: sending cleaned copy for event %s failed (status=%s)",
                event.event_id,
                response.status_code,
            )
            return

        redaction = await self._client.room_redact(
            room_id=room.room_id,
            event_id=event.event_id,
            reason=_REDACTION_REASON,
            tx_id=str(uuid.uuid4()),
        )
        if isinstance(redaction, RoomRedactError):
            LOGGER.warning(
                "Matrix: cleaned copy posted, but redacting event %s failed "
                "(status=%s); the bot needs a sufficient power level",
                event.event_id,
                redaction.status_code,
            )
            return
        LOGGER.info(
            "Matrix: replaced event %s with a cleaned copy in room %s",
            event.event_id,
            room.room_id,
        )


def _build_cleaned_reply(result: CleanResult, header: str = "") -> tuple[str, str]:
    body = "\n".join(f"- {url}" for url in result.cleaned_urls)
    header = header.strip()
    text = f"{header}\n{body}" if header else body
    formatted_body = "<br>".join(html.escape(line) for line in text.splitlines())
    return text, formatted_body


def _replace_in_formatted_body(formatted_body: str, changes: tuple[LinkChange, ...]) -> str:
    """Replace dirty URLs in Matrix formatted_body (HTML) content.

    Matrix clients escape ampersands as ``&amp;`` in href attributes, so both
    the raw and HTML-escaped spelling are replaced.
    """

    updated = formatted_body
    for change in sorted(changes, key=lambda item: len(item.original), reverse=True):
        escaped_original = html.escape(change.original, quote=True)
        escaped_cleaned = html.escape(change.cleaned, quote=True)
        updated = updated.replace(escaped_original, escaped_cleaned)
        updated = updated.replace(change.original, change.cleaned)
    return updated
