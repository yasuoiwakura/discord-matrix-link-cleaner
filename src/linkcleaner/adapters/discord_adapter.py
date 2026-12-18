"""Discord adapter.

Discord only permits a bot to edit messages it authored itself.  Editing a
foreign message is therefore impossible, even with Manage Messages.  The
adapter offers a non-destructive reply by default and an optional, destructive
"repost" mode for deployments that explicitly want the original replaced.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable

import discord

from ..cleaner.youtube import CleanResult, clean_text
from ..config import Action, DiscordConfig
from ..health import HealthState

LOGGER = logging.getLogger(__name__)
MAX_DISCORD_MESSAGE_LENGTH = 2000


class DiscordAdapter:
    name = "discord"

    def __init__(self, config: DiscordConfig, health: HealthState) -> None:
        self._config = config
        self._health = health

        intents = discord.Intents.none()
        intents.guilds = True
        intents.guild_messages = True
        intents.message_content = True  # privileged; enable it in the dev portal

        self._client = discord.Client(intents=intents)
        self._client.event(self.on_connect)
        self._client.event(self.on_ready)
        self._client.event(self.on_guild_join)
        self._client.event(self.on_guild_remove)
        self._client.event(self.on_disconnect)
        self._client.event(self.on_resumed)
        self._client.event(self.on_message)

    async def run(self) -> None:
        LOGGER.info("Discord: logging in and connecting to the gateway")
        try:
            await self._client.start(self._config.token)
        except Exception as exc:
            LOGGER.error("Discord: connection failed (%s)", type(exc).__name__)
            raise
        finally:
            self._health.set_ready(self.name, False)

    async def stop(self) -> None:
        self._health.set_ready(self.name, False)
        if not self._client.is_closed():
            await self._client.close()

    async def on_connect(self) -> None:
        LOGGER.info("Discord gateway connected, waiting for READY")

    async def on_ready(self) -> None:
        user = self._client.user
        guild_count = len(self._client.guilds)
        LOGGER.info("Discord connected as %s (guilds: %d)", user, guild_count)
        if guild_count == 0:
            LOGGER.warning(
                "Discord bot is not a member of any guild. Install it with the "
                "'bot' scope and the required permissions."
            )
        self._health.set_ready(self.name, True)

    async def on_guild_join(self, guild: discord.Guild) -> None:
        LOGGER.info(
            "Discord: joined guild '%s' (id=%s); guilds: %d",
            guild.name,
            guild.id,
            len(self._client.guilds),
        )

    async def on_guild_remove(self, guild: discord.Guild) -> None:
        LOGGER.warning(
            "Discord: removed from guild '%s' (id=%s); guilds: %d",
            guild.name,
            guild.id,
            len(self._client.guilds),
        )

    async def on_disconnect(self) -> None:
        LOGGER.warning("Discord connection lost")
        self._health.set_ready(self.name, False)

    async def on_resumed(self) -> None:
        LOGGER.info("Discord connection resumed")
        self._health.set_ready(self.name, True)

    async def on_message(self, message: discord.Message) -> None:
        # Ignore own messages and other bots (including webhooks) to avoid
        # feedback loops.  DMs are out of scope; guild channels and threads are
        # covered by the guild_messages intent.
        if message.author.bot or message.guild is None:
            return
        if not message.content:
            return

        LOGGER.debug(
            "Discord: message received (id=%s, channel=%s, guild=%s)",
            message.id,
            message.channel.id,
            message.guild.id,
        )

        result = clean_text(message.content)
        if not result.changed:
            LOGGER.debug("Discord: message %s contains no cleanable YouTube links", message.id)
            return
        if self._config.action is Action.OFF:
            LOGGER.debug(
                "Discord message %s contains cleanable links; action is off",
                message.id,
            )
            return

        try:
            if self._config.action is Action.REPLY:
                await self._reply_with_cleaned_links(message, result)
            elif self._config.action is Action.REPOST:
                await self._repost_cleaned_message(message, result)
        except discord.Forbidden:
            LOGGER.warning(
                "Discord permission denied while handling message %s in channel %s",
                message.id,
                message.channel.id,
            )
        except discord.NotFound:
            LOGGER.info("Discord message %s disappeared before it could be handled", message.id)
        except discord.HTTPException as exc:
            LOGGER.warning(
                "Discord API error while handling message %s (status=%s, code=%s)",
                message.id,
                exc.status,
                exc.code,
            )
        except Exception:  # pragma: no cover - defensive isolation
            LOGGER.exception("Unexpected Discord error while handling message %s", message.id)

    async def _reply_with_cleaned_links(
        self, message: discord.Message, result: CleanResult
    ) -> None:
        content = _format_cleaned_links(result.cleaned_urls, self._config.reply_header)
        await message.reply(
            content,
            mention_author=False,
            allowed_mentions=discord.AllowedMentions.none(),
            suppress_embeds=True,
        )
        LOGGER.info(
            "Discord: posted cleaned links for message %s in channel %s",
            message.id,
            message.channel.id,
        )

    async def _repost_cleaned_message(self, message: discord.Message, result: CleanResult) -> None:
        prefix = f"**{message.author.display_name}** wrote:\n"
        content = _truncate(prefix + result.text, MAX_DISCORD_MESSAGE_LENGTH)

        # Send first, delete second.  If deletion fails, the cleaned copy still
        # exists and the original remains; no message is lost.
        await message.channel.send(
            content,
            allowed_mentions=discord.AllowedMentions.none(),
            suppress_embeds=True,
        )
        try:
            await message.delete()
        except discord.NotFound:
            return
        except discord.Forbidden:
            LOGGER.warning(
                "Discord: cleaned message posted, but deleting message %s requires Manage Messages",
                message.id,
            )
            return
        LOGGER.info(
            "Discord: replaced message %s with a cleaned copy in channel %s",
            message.id,
            message.channel.id,
        )


def _format_cleaned_links(urls: Iterable[str], header: str = "") -> str:
    unique_urls = tuple(urls)
    body = "\n".join(f"- {url}" for url in unique_urls)
    header = header.strip()
    text = f"{header}\n{body}" if header else body
    return _truncate(text.rstrip(), MAX_DISCORD_MESSAGE_LENGTH)


def _truncate(value: str, limit: int) -> str:
    if len(value) <= limit:
        return value
    return value[: max(0, limit - 1)] + "…"
