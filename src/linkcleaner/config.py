"""Environment-based configuration."""

from __future__ import annotations

import logging
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import Enum
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """Raised when environment configuration is invalid."""


class Action(str, Enum):
    """What to do when a message contains tracking parameters."""

    REPLY = "reply"
    REPOST = "repost"
    OFF = "off"


@dataclass(frozen=True, slots=True)
class DiscordConfig:
    token: str = field(repr=False)
    action: Action = Action.REPLY
    reply_header: str = ""


@dataclass(frozen=True, slots=True)
class MatrixConfig:
    homeserver: str
    user: str
    action: Action = Action.REPLY
    password: str | None = field(default=None, repr=False)
    access_token: str | None = field(default=None, repr=False)
    device_id: str | None = None
    device_name: str = "youtube-cleaner"
    sync_timeout_ms: int = 30_000
    reply_header: str = ""


@dataclass(frozen=True, slots=True)
class Settings:
    discord: DiscordConfig | None
    matrix: MatrixConfig | None
    log_level: str = "INFO"
    health_host: str = "0.0.0.0"
    health_port: int = 8080

    @property
    def enabled_platforms(self) -> tuple[str, ...]:
        platforms: list[str] = []
        if self.discord is not None:
            platforms.append("discord")
        if self.matrix is not None:
            platforms.append("matrix")
        return tuple(platforms)

    def secrets(self) -> tuple[str, ...]:
        """Secret values that must never appear in logs."""

        values: list[str] = []
        if self.discord is not None:
            values.append(self.discord.token)
        if self.matrix is not None:
            if self.matrix.password:
                values.append(self.matrix.password)
            if self.matrix.access_token:
                values.append(self.matrix.access_token)
        return tuple(value for value in values if value)

    @classmethod
    def from_env(cls) -> Settings:
        return cls.from_mapping(os.environ)

    @classmethod
    def from_mapping(cls, env: Mapping[str, str]) -> Settings:
        discord_enabled = _env_bool(env, "DISCORD_ENABLED", False)
        matrix_enabled = _env_bool(env, "MATRIX_ENABLED", False)
        reply_header = _env_str(env, "REPLY_HEADER")

        if not discord_enabled and not matrix_enabled:
            raise ConfigError(
                "At least one platform must be enabled (DISCORD_ENABLED or MATRIX_ENABLED)."
            )

        discord: DiscordConfig | None = None
        if discord_enabled:
            token = _env_str(env, "DISCORD_TOKEN")
            if not token:
                raise ConfigError("DISCORD_TOKEN is required when Discord is enabled.")
            discord = DiscordConfig(
                token=token,
                action=_env_action(env, "DISCORD_ACTION", Action.REPLY),
                reply_header=reply_header,
            )

        matrix: MatrixConfig | None = None
        if matrix_enabled:
            homeserver = _env_str(env, "MATRIX_HOMESERVER").rstrip("/")
            user = _env_str(env, "MATRIX_USER")
            password = _env_raw(env, "MATRIX_PASSWORD") or None
            access_token = _env_str(env, "MATRIX_ACCESS_TOKEN") or None

            if not homeserver:
                raise ConfigError("MATRIX_HOMESERVER is required when Matrix is enabled.")
            try:
                homeserver_parts = urlsplit(homeserver)
            except ValueError as exc:
                raise ConfigError("MATRIX_HOMESERVER is not a valid URL.") from exc
            if homeserver_parts.scheme not in {"http", "https"} or not homeserver_parts.netloc:
                raise ConfigError("MATRIX_HOMESERVER must be an http(s) URL.")
            if not user:
                raise ConfigError("MATRIX_USER is required when Matrix is enabled.")
            if not user.startswith("@") or ":" not in user:
                raise ConfigError(
                    "MATRIX_USER must be a full Matrix user id, for example "
                    "@youtube-cleaner:example.org."
                )
            if not password and not access_token:
                raise ConfigError(
                    "Set MATRIX_ACCESS_TOKEN (recommended) or MATRIX_PASSWORD "
                    "when Matrix is enabled."
                )

            matrix = MatrixConfig(
                homeserver=homeserver,
                user=user,
                action=_env_action(env, "MATRIX_ACTION", Action.REPLY),
                password=password,
                access_token=access_token,
                device_id=_env_str(env, "MATRIX_DEVICE_ID") or None,
                device_name=_env_str(env, "MATRIX_DEVICE_NAME") or "youtube-cleaner",
                sync_timeout_ms=_env_int(
                    env,
                    "MATRIX_SYNC_TIMEOUT_MS",
                    default=30_000,
                    minimum=1_000,
                    maximum=300_000,
                ),
                reply_header=reply_header,
            )

        log_level = (_env_str(env, "LOG_LEVEL") or "INFO").upper()
        if not isinstance(getattr(logging, log_level, None), int):
            raise ConfigError(f"LOG_LEVEL is not a valid logging level: {log_level}")

        return cls(
            discord=discord,
            matrix=matrix,
            log_level=log_level,
            health_host=_env_str(env, "HEALTH_HOST") or "0.0.0.0",
            health_port=_env_int(
                env,
                "HEALTH_PORT",
                default=8080,
                minimum=1,
                maximum=65535,
            ),
        )


def _env_str(env: Mapping[str, str], name: str) -> str:
    return (env.get(name) or "").strip()


def _env_raw(env: Mapping[str, str], name: str) -> str:
    """Return a value without trimming, for passwords that may contain spaces."""

    return env.get(name) or ""


def _env_bool(env: Mapping[str, str], name: str, default: bool) -> bool:
    raw = _env_str(env, name)
    if not raw:
        return default
    value = raw.lower()
    if value in {"1", "true", "yes", "on"}:
        return True
    if value in {"0", "false", "no", "off"}:
        return False
    raise ConfigError(f"{name} must be a boolean (true/false).")


def _env_int(
    env: Mapping[str, str],
    name: str,
    *,
    default: int,
    minimum: int,
    maximum: int,
) -> int:
    raw = _env_str(env, name)
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be an integer.") from exc
    if value < minimum or value > maximum:
        raise ConfigError(f"{name} must be between {minimum} and {maximum}.")
    return value


def _env_action(env: Mapping[str, str], name: str, default: Action) -> Action:
    raw = _env_str(env, name)
    if not raw:
        return default
    try:
        return Action(raw.lower())
    except ValueError as exc:
        allowed = ", ".join(action.value for action in Action)
        raise ConfigError(f"{name} must be one of: {allowed}.") from exc
