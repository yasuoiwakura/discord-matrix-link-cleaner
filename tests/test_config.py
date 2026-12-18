from __future__ import annotations

import pytest

from linkcleaner.config import Action, ConfigError, Settings


def base_env(**overrides: str) -> dict[str, str]:
    env = {
        "DISCORD_ENABLED": "true",
        "DISCORD_TOKEN": "discord-secret",
        "MATRIX_ENABLED": "false",
    }
    env.update(overrides)
    return env


def test_discord_only_configuration() -> None:
    settings = Settings.from_mapping(base_env())

    assert settings.discord is not None
    assert settings.discord.token == "discord-secret"
    assert settings.discord.action is Action.REPLY
    assert settings.discord.reply_header == ""
    assert settings.matrix is None
    assert settings.enabled_platforms == ("discord",)
    assert settings.secrets() == ("discord-secret",)


def test_reply_header_is_shared_and_optional() -> None:
    settings = Settings.from_mapping(base_env(REPLY_HEADER="f*ck tracking 😊"))

    assert settings.discord is not None
    assert settings.discord.reply_header == "f*ck tracking 😊"


def test_matrix_token_configuration() -> None:
    settings = Settings.from_mapping(
        {
            "DISCORD_ENABLED": "false",
            "MATRIX_ENABLED": "true",
            "MATRIX_HOMESERVER": "https://matrix.example.org/",
            "MATRIX_USER": "@cleaner:example.org",
            "MATRIX_ACCESS_TOKEN": "matrix-secret",
            "MATRIX_ACTION": "repost",
            "MATRIX_SYNC_TIMEOUT_MS": "45000",
        }
    )

    assert settings.matrix is not None
    assert settings.matrix.homeserver == "https://matrix.example.org"
    assert settings.matrix.access_token == "matrix-secret"
    assert settings.matrix.password is None
    assert settings.matrix.action is Action.REPOST
    assert settings.matrix.sync_timeout_ms == 45_000
    assert settings.secrets() == ("matrix-secret",)


def test_at_least_one_platform_must_be_enabled() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping({"DISCORD_ENABLED": "false", "MATRIX_ENABLED": "false"})


def test_discord_token_is_required() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(base_env(DISCORD_TOKEN=""))


def test_matrix_requires_credentials() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(
            {
                "MATRIX_ENABLED": "true",
                "MATRIX_HOMESERVER": "https://matrix.example.org",
                "MATRIX_USER": "@cleaner:example.org",
            }
        )


def test_matrix_user_must_be_a_full_mxid() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(
            {
                "MATRIX_ENABLED": "true",
                "MATRIX_HOMESERVER": "https://matrix.example.org",
                "MATRIX_USER": "cleaner",
                "MATRIX_PASSWORD": "secret",
            }
        )


def test_matrix_homeserver_must_be_valid() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(
            {
                "MATRIX_ENABLED": "true",
                "MATRIX_HOMESERVER": "https://[",
                "MATRIX_USER": "@cleaner:example.org",
                "MATRIX_PASSWORD": "secret",
            }
        )


def test_invalid_action_is_rejected() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(base_env(DISCORD_ACTION="delete-everything"))


def test_invalid_boolean_is_rejected() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(base_env(DISCORD_ENABLED="maybe"))


def test_invalid_health_port_is_rejected() -> None:
    with pytest.raises(ConfigError):
        Settings.from_mapping(base_env(HEALTH_PORT="70000"))


def test_matrix_password_whitespace_is_preserved() -> None:
    settings = Settings.from_mapping(
        {
            "MATRIX_ENABLED": "true",
            "MATRIX_HOMESERVER": "https://matrix.example.org",
            "MATRIX_USER": "@cleaner:example.org",
            "MATRIX_PASSWORD": "  secret with spaces  ",
        }
    )

    assert settings.matrix is not None
    assert settings.matrix.password == "  secret with spaces  "


def test_secrets_are_hidden_from_repr() -> None:
    settings = Settings.from_mapping(
        {
            "MATRIX_ENABLED": "true",
            "MATRIX_HOMESERVER": "https://matrix.example.org",
            "MATRIX_USER": "@cleaner:example.org",
            "MATRIX_PASSWORD": "password-secret",
            "MATRIX_ACCESS_TOKEN": "token-secret",
        }
    )
    representation = repr(settings)

    assert "password-secret" not in representation
    assert "token-secret" not in representation
