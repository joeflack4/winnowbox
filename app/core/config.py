"""Configuration: plain settings from the environment, secrets from three JSON values.

Environment the container receives (WP10 wires these; the three secret values come from
Secret Manager, one JSON object each):

====================== =============================================================================
Name                   Meaning
====================== =============================================================================
``WINNOWBOX_CORE``     JSON of secret ``winnowbox-core``: ``database_url``, ``password_hash``
                       (scrypt, from ``app.core.auth.hash_password``), ``session_key`` (at least 32
                       random characters) and ``agent_token_hash`` (hex sha256 of the agent bearer
                       token, from ``app.core.auth.hash_agent_token``). Optional: ``owner_email``, the
                       owner's sign-in address, used while the database still has the placeholder.
``WINNOWBOX_GMAIL``    JSON of secret ``winnowbox-gmail``: ``client_id``, ``client_secret``,
                       ``refresh_token``, ``address``. ``{}`` or unset means "not connected".
``WINNOWBOX_CLAUDE``   JSON of secret ``winnowbox-claude``: ``fire_url``, ``fire_token``.
                       ``{}`` or unset means "not connected".
``WINNOWBOX_GOOGLE``   JSON of secret ``winnowbox-google``: ``client_id``, ``client_secret`` of the OAuth
                       client for "Sign in with Google" (not the Gmail one). ``{}`` or unset means the
                       feature is off: its routes answer 404.
``WINNOWBOX_TURNSTILE``  JSON of secret ``winnowbox-turnstile``: ``site_key``, ``secret_key`` of a Cloudflare
                       Turnstile widget, the bot check on sign-up. ``{}`` or unset means it is off: no
                       widget and no call to Cloudflare.
``WINNOWBOX_GMAIL_CONNECT``  JSON of secret ``winnowbox-gmail-connect``: ``client_id``, ``client_secret`` of the OAuth
                       client people connect their own Gmail with, and ``token_key``, the key their tokens are
                       encrypted with (base64url of 32 random bytes). ``{}`` or unset means it is off.
``GMAIL_CONNECT``      ``1`` lets people connect and use their own Gmail. Default: off. With the secret but not this,
                       connected mailboxes are paused and can still be disconnected.
``GOOGLE_STANDIN_URL``  A local stand-in for Google, for tests and demos (``e2e/fake_google.py``). Only on localhost,
                       and refused on Cloud Run.
``<NAME>_FILE``        For each of the names above, a path to a file holding the same JSON
                       (a mounted secret). Used only when ``<NAME>`` itself is not set.
``DATABASE_URL``       Postgres address. Wins over ``database_url`` in the core secret (CI, tests).
``DATABASE_REQUEST_URL``, ``DATABASE_AUTH_URL``  Separate logins instead (off unless set; also the core secret's
                       ``request_database_url`` and ``auth_database_url``). docs/runbooks/separate-db-logins.md.
``PUBLIC_BASE_URL``    The app's public origin, for example ``https://app.example.com``. Builds the
                       callback URL, the allowed ``Origin`` and the cookie flavour. ``http`` is
                       accepted only for ``localhost``, ``127.0.0.1`` and ``[::1]``. Defaults to
                       ``http://localhost:8000`` unless the real Gmail mode or a routine/local
                       runner needs it; it must be ``https`` on Cloud Run (``K_SERVICE`` is set).
``GMAIL_MODE``         ``demo`` (default) or ``real``.
``RUNNER_MODE``        ``demo`` (default), ``disabled``, ``routine`` or ``local``.
``RUNNER_DELIVERY``    ``callback`` (default) or ``connector``.
``INBOX_MAX_THREADS``, ``RUN_TIMEOUT_MINUTES``  integers.
``RUNNER_MAX_FIRES_PER_HOUR``  integer, 1 to 10000, default 600. Only the fallback: the owner's Settings page value wins.
``RUNNER_MAX_CONCURRENT_RUNS``  integer, 1 to 100, default 5: runs in flight at once. Also only the fallback.
``LLM_MODE``           The model behind Fresh Start: ``off``, ``fake`` (made-up answers, never with real
                       Gmail) or ``huggingface``. Default: ``fake`` with ``GMAIL_MODE=demo``, else ``off``.
``SKILLS_AI``          ``1``: the owner's library skills are answered by the model of ``LLM_MODE``, which gets the
                       listed emails' text and has no tools (``app/runner/model.py``). Off by default.
``HOSTED_AI``          ``1``: other people can switch on the hosted AI (``app/ai/hosted.py``), paid with
                       ``WINNOWBOX_HF``. Off by default. Also needs ``LLM_MODE=huggingface``.
``HOSTED_AI_DAILY_USD``  US dollars of hosted AI for each person a day (UTC). Default 10. Not for the owner.
``HOSTED_AI_DAILY_USD_ALL``  The same for everyone together (the owner not included). Default 10.
``LLM_MODEL``          The Hugging Face model, ``owner/name`` with an optional ``:provider``.
``WINNOWBOX_HF``       JSON of secret ``winnowbox-hf``: ``token``. Unset or ``{}`` means Fresh Start says it is
                       not available. ``WINNOWBOX_HF_FILE`` works as for the others.
``FRESH_START_DEMO_LIMIT``, ``FRESH_START_DAILY_LIMIT``  integers: emails read by AI per person in total
                       (default 100) and units a day for everyone together (default 1000).
``SIGNUPS_OPEN``       ``1`` lets anyone make an account. Default: closed.
``SIGNUP_ALERT_PER_HOUR``  integer: the owner is alerted when more accounts than this are made in an hour (default 10).
``PAYMENTS_MODE``      ``off`` (default), ``standin`` (no money, never on Cloud Run), ``test`` or ``live``.
                       ``live`` also needs ``ALLOW_LIVE_PAYMENTS=1``.
``WINNOWBOX_STRIPE``   JSON: ``secret_key`` and ``webhook_secret``. Needed for ``test`` and ``live`` only.
``HELP_URL``           The help assistant's service (``app/help``), ``https`` (``http`` only for localhost).
``HELP_APP_KEY``       Its app key, the value alone. Without both there is no help assistant.
``IMAGE_STANDIN_URL``  A local stand-in for the servers emails load pictures from, for tests and demos.
``CONNECTED_GMAIL_AI``  Whether an AI may read a Gmail that somebody connected themselves: ``off`` (default),
                       ``clicks`` (only library skills on emails they ticked) or ``all``. The owner decides.
``AI_STANDIN_URL``     A local stand-in for the AI providers people connect, for tests and demos
                       (``e2e/fake_ai.py``). Only with the test hooks, on localhost.
``TEST_HOOKS``         ``1`` mounts the test routes. Refused with ``GMAIL_MODE=real``.
====================== =============================================================================

Start-up refuses (``ConfigError``): ``TEST_HOOKS`` with ``GMAIL_MODE=real``, and
``GMAIL_MODE=real`` with ``RUNNER_MODE=demo`` (guide section 6). Nothing in this module puts a
secret value in an error message or in a ``repr``.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

from fastapi import Request
from pydantic import Field, ValidationError
from pydantic_settings import BaseSettings, PydanticBaseSettingsSource, SettingsConfigDict

__all__ = [
    "DEFAULT_LLM_MODEL",
    "ClaudeSecrets",
    "Config",
    "ConfigError",
    "CoreSecrets",
    "GmailConnectSecrets",
    "GmailSecrets",
    "GoogleSecrets",
    "PaymentsMode",
    "StripeSecrets",
    "TurnstileSecrets",
    "config_for",
    "get_config",
    "load_config",
]

logger = logging.getLogger("winnowbox.config")

DEFAULT_PUBLIC_BASE_URL = "http://localhost:8000"
LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})

PaymentsMode = Literal["off", "standin", "test", "live"]

SECRET_ENV_NAMES = {
    "core": "WINNOWBOX_CORE",
    "gmail": "WINNOWBOX_GMAIL",
    "claude": "WINNOWBOX_CLAUDE",
    "hf": "WINNOWBOX_HF",
    "google": "WINNOWBOX_GOOGLE",
    "turnstile": "WINNOWBOX_TURNSTILE",
    "gmail_connect": "WINNOWBOX_GMAIL_CONNECT",
}
DEFAULT_LLM_MODEL = (
    "openai/gpt-oss-20b:deepinfra"  # one named host, so it is known who reads the emails (docs/research/providers.md)
)


class ConfigError(RuntimeError):
    """The configuration is unusable. The message names settings, never their values."""


# ---------------------------------------------------------------- secrets


@dataclass(frozen=True, repr=False)
class CoreSecrets:
    """The ``winnowbox-core`` secret. Any field may be ``None`` (login then always fails)."""

    database_url: str | None = None
    request_database_url: str | None = None
    auth_database_url: str | None = None
    password_hash: str | None = None
    session_key: str | None = None
    agent_token_hash: str | None = None
    owner_email: str | None = None

    def __repr__(self) -> str:
        return "CoreSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class GmailSecrets:
    """The ``winnowbox-gmail`` secret (WP2 builds ``RealGmail`` from it)."""

    client_id: str
    client_secret: str
    refresh_token: str
    address: str

    def __repr__(self) -> str:
        return "GmailSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class ClaudeSecrets:
    """The ``winnowbox-claude`` secret (WP4 builds ``RoutineRunner`` from it)."""

    fire_url: str
    fire_token: str

    def __repr__(self) -> str:
        return "ClaudeSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class StripeSecrets:
    """The ``winnowbox-stripe`` secret."""

    secret_key: str
    webhook_secret: str

    def __repr__(self) -> str:
        return "StripeSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class GoogleSecrets:
    """The ``winnowbox-google`` secret: the OAuth client that "Sign in with Google" uses (``app/core/google_signin.py``)."""

    client_id: str
    client_secret: str

    def __repr__(self) -> str:
        return "GoogleSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class GmailConnectSecrets:
    """The ``winnowbox-gmail-connect`` secret (``app/gmail/connections.py``). Not the owner's ``GmailSecrets``."""

    client_id: str
    client_secret: str
    token_key: str

    def __repr__(self) -> str:
        return "GmailConnectSecrets(<redacted>)"


@dataclass(frozen=True, repr=False)
class TurnstileSecrets:
    """The ``winnowbox-turnstile`` secret (``app/core/turnstile.py``). ``site_key`` is public: the page needs it."""

    site_key: str
    secret_key: str

    def __repr__(self) -> str:
        return "TurnstileSecrets(<redacted>)"


# ---------------------------------------------------------------- config


class Config(BaseSettings):
    """Validated settings. Built by ``load_config`` only; the environment is read there, not here."""

    model_config = SettingsConfigDict(extra="forbid", frozen=True)

    gmail_mode: Literal["demo", "real"] = "demo"
    runner_mode: Literal["demo", "disabled", "routine", "local"] = "demo"
    runner_delivery: Literal["callback", "connector"] = "callback"
    database_url: str = Field(repr=False)
    request_database_url: str | None = Field(default=None, repr=False)
    auth_database_url: str | None = Field(default=None, repr=False)
    public_base_url: str = DEFAULT_PUBLIC_BASE_URL
    inbox_max_threads: int = Field(default=300, ge=1, le=5000)
    run_timeout_minutes: int = Field(default=20, ge=1, le=1440)
    runner_max_fires_per_hour: int = Field(default=600, ge=1, le=10000)
    runner_max_concurrent_runs: int = Field(default=5, ge=1, le=100)
    llm_mode: Literal["off", "fake", "huggingface"] = "off"
    llm_model: str = Field(default=DEFAULT_LLM_MODEL, max_length=200, pattern=r"^[\w.-]+/[\w.-]+(:[\w.-]+)?$")
    fresh_start_demo_limit: int = Field(default=100, ge=0, le=1_000_000)
    fresh_start_daily_limit: int = Field(default=1000, ge=0, le=10_000_000)
    skills_ai: bool = False
    hosted_ai: bool = False
    hosted_ai_daily_usd: Decimal = Field(default=Decimal(10), ge=0, le=99_999, decimal_places=6)
    hosted_ai_daily_usd_all: Decimal = Field(default=Decimal(10), ge=0, le=99_999, decimal_places=6)
    test_hooks: bool = False
    signups_open: bool = False
    signup_alert_per_hour: int = Field(default=10, ge=1, le=100_000)
    payments_mode: PaymentsMode = "off"
    core: CoreSecrets = Field(default_factory=CoreSecrets, repr=False)
    gmail_secrets: GmailSecrets | None = Field(default=None, repr=False)
    claude_secrets: ClaudeSecrets | None = Field(default=None, repr=False)
    stripe_secrets: StripeSecrets | None = Field(default=None, repr=False)
    hf_token: str | None = Field(default=None, repr=False)
    google_secrets: GoogleSecrets | None = Field(default=None, repr=False)
    turnstile_secrets: TurnstileSecrets | None = Field(default=None, repr=False)
    help_url: str = ""
    help_app_key: str | None = Field(default=None, repr=False)
    gmail_connect: bool = False
    gmail_connect_secrets: GmailConnectSecrets | None = Field(default=None, repr=False)
    google_standin_url: str | None = None
    connected_gmail_ai: Literal["off", "clicks", "all"] = "off"
    ai_standin_url: str | None = None
    image_standin_url: str | None = None

    @classmethod
    def settings_customise_sources(
        cls,
        settings_cls: type[BaseSettings],
        init_settings: PydanticBaseSettingsSource,
        env_settings: PydanticBaseSettingsSource,
        dotenv_settings: PydanticBaseSettingsSource,
        file_secret_settings: PydanticBaseSettingsSource,
    ) -> tuple[PydanticBaseSettingsSource, ...]:
        return (init_settings,)  # the environment is read by load_config, from an explicit mapping

    @property
    def origin(self) -> str:
        """``scheme://host[:port]`` of ``public_base_url``: the one ``Origin`` the app accepts."""
        parts = urlsplit(self.public_base_url)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def google_sign_in(self) -> bool:
        """True when "Sign in with Google" has its client. Without it, the routes answer 404."""
        return self.google_secrets is not None

    @property
    def secure_cookies(self) -> bool:
        """True for an https public address. Only localhost over http gets the plain cookie."""
        return urlsplit(self.public_base_url).scheme == "https"


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"", "0", "false", "no", "off"}


def _parse_bool(name: str, raw: str) -> bool:
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be 1 or 0")


def _read_secret_json(env: Mapping[str, str], name: str) -> dict[str, Any] | None:
    """The parsed JSON object in ``$name`` or in the file named by ``$name_FILE``; ``None`` if unset or ``{}``."""
    raw = env.get(name)
    if raw is None and env.get(f"{name}_FILE"):
        try:
            raw = Path(env[f"{name}_FILE"]).read_text(encoding="utf-8")
        except OSError:
            raise ConfigError(f"{name}_FILE cannot be read") from None
    if raw is None or not raw.strip():
        return None
    try:
        data = json.loads(raw)
    except ValueError:
        raise ConfigError(f"{name} is not valid JSON") from None
    if not isinstance(data, dict):
        raise ConfigError(f"{name} must be a JSON object")
    return data or None


def _text(data: Mapping[str, Any], name: str, key: str) -> str | None:
    value = data.get(key)
    if value is None or value == "":
        return None
    if not isinstance(value, str):
        raise ConfigError(f"{name}.{key} must be a string")
    return value


def _required_keys(data: Mapping[str, Any], name: str, keys: tuple[str, ...]) -> dict[str, str]:
    values = {key: _text(data, name, key) for key in keys}
    missing = [key for key, value in values.items() if value is None]
    if missing:
        raise ConfigError(f"{name} is missing: {', '.join(missing)}")
    return {key: value for key, value in values.items() if value is not None}


def _stripe_secrets(env: Mapping[str, str], mode: str) -> StripeSecrets | None:
    """Stripe's keys, only when they are used, and only the kind that fits the mode."""
    if mode == "standin" and env.get("K_SERVICE"):
        raise ConfigError("PAYMENTS_MODE=standin is refused on Cloud Run")
    if mode not in ("test", "live"):
        return None
    if mode == "live" and not _parse_bool("ALLOW_LIVE_PAYMENTS", env.get("ALLOW_LIVE_PAYMENTS", "")):
        raise ConfigError("PAYMENTS_MODE=live also needs ALLOW_LIVE_PAYMENTS=1")
    raw = _read_secret_json(env, "WINNOWBOX_STRIPE") or {}
    secrets = StripeSecrets(**_required_keys(raw, "WINNOWBOX_STRIPE", ("secret_key", "webhook_secret")))
    if not secrets.secret_key.startswith((f"sk_{mode}_", f"rk_{mode}_")):
        raise ConfigError(f"WINNOWBOX_STRIPE.secret_key isn't a key for the {mode} mode")
    return secrets


def _help_settings(env: Mapping[str, str]) -> tuple[str, str | None]:
    """The help assistant's address and key, or ``("", None)``: it is off. A wrong address never stops the app."""
    url = (env.get("HELP_URL") or "").strip().rstrip("/")
    key = (env.get("HELP_APP_KEY") or "").strip()
    if not url or not key:
        return "", None
    try:
        parts = urlsplit(url)
        host, user, _ = parts.hostname or "", parts.username, parts.port  # reading the port checks it
    except ValueError:
        host, user = "", None
    local = host in LOCAL_HOSTS or host.endswith(".localhost")
    if not host or user or not (parts.scheme == "https" or (parts.scheme == "http" and local)):
        logger.warning("HELP_URL must be an https address (http only for localhost): the help assistant is off")
        return "", None
    return url, key


def _gmail_connect_secrets(env: Mapping[str, str]) -> GmailConnectSecrets | None:
    from app.core.token_box import decode_key

    name = SECRET_ENV_NAMES["gmail_connect"]
    raw = _read_secret_json(env, name)
    if raw is None:
        return None
    secrets = GmailConnectSecrets(**_required_keys(raw, name, ("client_id", "client_secret", "token_key")))
    try:
        decode_key(secrets.token_key)
    except ValueError:
        raise ConfigError(f"{name}.token_key must be base64url of 32 bytes") from None
    return secrets


def _hooked_standin_url(env: Mapping[str, str], name: str) -> str | None:
    """A local stand-in for outside servers, for tests and demos. Only with the test hooks, which are refused with
    real Gmail."""
    raw = env.get(name)
    if not raw:
        return None
    if env.get("K_SERVICE") or not _parse_bool("TEST_HOOKS", env.get("TEST_HOOKS", "")):
        raise ConfigError(f"{name} needs TEST_HOOKS=1 and is refused on Cloud Run")
    parts = urlsplit(raw)
    if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS or parts.port is None or parts.path.strip("/"):
        raise ConfigError(f"{name} must be http://localhost:PORT")
    return f"http://{parts.netloc}"


def _standin_url(env: Mapping[str, str]) -> str | None:
    """The local stand-in for Google. People's codes and tokens go there, so it can only be this computer."""
    raw = env.get("GOOGLE_STANDIN_URL")
    if not raw:
        return None
    if env.get("K_SERVICE"):
        raise ConfigError("GOOGLE_STANDIN_URL is refused on Cloud Run")
    parts = urlsplit(raw)
    if parts.scheme != "http" or parts.hostname not in LOCAL_HOSTS or parts.path.strip("/") or parts.query:
        raise ConfigError("GOOGLE_STANDIN_URL must be http://localhost:PORT")
    return f"http://{parts.netloc}"


def _check_public_url(url: str, *, on_cloud_run: bool) -> str:
    parts = urlsplit(url.strip())
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ConfigError("PUBLIC_BASE_URL must be an http(s) address")
    hostname = parts.hostname or ""
    if parts.scheme == "http" and hostname not in LOCAL_HOSTS and not hostname.endswith(".localhost"):
        raise ConfigError("PUBLIC_BASE_URL may use http only for localhost")
    if on_cloud_run and parts.scheme != "https":
        raise ConfigError("PUBLIC_BASE_URL must be https on Cloud Run")
    return f"{parts.scheme}://{parts.netloc}{parts.path.rstrip('/')}"


def load_config(env: Mapping[str, str] | None = None) -> Config:
    """Read the settings from ``env`` (default: the process environment) and check the mode rules.

    Raises ``ConfigError`` with a message that names settings, never values.
    """
    if env is None:
        import os

        env = os.environ

    core_raw = _read_secret_json(env, SECRET_ENV_NAMES["core"]) or {}
    core_name = SECRET_ENV_NAMES["core"]
    core = CoreSecrets(
        database_url=_text(core_raw, core_name, "database_url"),
        request_database_url=_text(core_raw, core_name, "request_database_url"),
        auth_database_url=_text(core_raw, core_name, "auth_database_url"),
        password_hash=_text(core_raw, core_name, "password_hash"),
        session_key=_text(core_raw, core_name, "session_key"),
        agent_token_hash=_text(core_raw, core_name, "agent_token_hash"),
        owner_email=_text(core_raw, core_name, "owner_email"),
    )
    if core.session_key is not None and len(core.session_key) < 32:
        raise ConfigError(f"{core_name}.session_key must be at least 32 characters")

    gmail_raw = _read_secret_json(env, SECRET_ENV_NAMES["gmail"])
    gmail = (
        GmailSecrets(
            **_required_keys(gmail_raw, "WINNOWBOX_GMAIL", ("client_id", "client_secret", "refresh_token", "address"))
        )
        if gmail_raw
        else None
    )
    claude_raw = _read_secret_json(env, SECRET_ENV_NAMES["claude"])
    claude = (
        ClaudeSecrets(**_required_keys(claude_raw, "WINNOWBOX_CLAUDE", ("fire_url", "fire_token")))
        if claude_raw
        else None
    )
    google_raw = _read_secret_json(env, SECRET_ENV_NAMES["google"])
    google = (
        GoogleSecrets(**_required_keys(google_raw, "WINNOWBOX_GOOGLE", ("client_id", "client_secret")))
        if google_raw
        else None
    )

    turnstile_raw = _read_secret_json(env, SECRET_ENV_NAMES["turnstile"])
    turnstile = (
        TurnstileSecrets(**_required_keys(turnstile_raw, "WINNOWBOX_TURNSTILE", ("site_key", "secret_key")))
        if turnstile_raw
        else None
    )

    payments_mode = env.get("PAYMENTS_MODE") or "off"
    stripe = _stripe_secrets(env, payments_mode)
    hf_raw = _read_secret_json(env, SECRET_ENV_NAMES["hf"]) or {}

    test_hooks = _parse_bool("TEST_HOOKS", env.get("TEST_HOOKS", ""))
    database_url = env.get("DATABASE_URL") or core.database_url
    request_url = env.get("DATABASE_REQUEST_URL") or core.request_database_url
    auth_url = env.get("DATABASE_AUTH_URL") or core.auth_database_url
    if request_url or auth_url:  # separate logins: the running app must not hold the owner's
        if not (request_url and auth_url):
            raise ConfigError("separate database logins need both request_database_url and auth_database_url")
        if database_url:
            raise ConfigError("remove DATABASE_URL and database_url when request and auth logins are set")
        # Test hooks empty the accounts, which only the owner can. Never on Cloud Run.
        database_url = env.get("DATABASE_OWNER_URL", "") if test_hooks and not env.get("K_SERVICE") else ""
    elif not database_url:
        raise ConfigError("DATABASE_URL is not set and the core secret has no database_url")
    gmail_mode = env.get("GMAIL_MODE", "demo") or "demo"
    runner_mode = env.get("RUNNER_MODE", "demo") or "demo"

    public_url = env.get("PUBLIC_BASE_URL")
    if public_url is None and (gmail_mode == "real" or runner_mode in ("routine", "local")):
        raise ConfigError("PUBLIC_BASE_URL is required with GMAIL_MODE=real or a routine or local runner")
    public_url = _check_public_url(public_url or DEFAULT_PUBLIC_BASE_URL, on_cloud_run=bool(env.get("K_SERVICE")))

    values: dict[str, Any] = {
        "gmail_mode": gmail_mode,
        "runner_mode": runner_mode,
        "database_url": database_url,
        "request_database_url": request_url,
        "auth_database_url": auth_url,
        "public_base_url": public_url,
        "test_hooks": test_hooks,
        "signups_open": _parse_bool("SIGNUPS_OPEN", env.get("SIGNUPS_OPEN", "")),
        "core": core,
        "gmail_secrets": gmail,
        "claude_secrets": claude,
        "payments_mode": payments_mode,
        "stripe_secrets": stripe,
        "skills_ai": _parse_bool("SKILLS_AI", env.get("SKILLS_AI", "")),
        "hosted_ai": _parse_bool("HOSTED_AI", env.get("HOSTED_AI", "")),
        "llm_mode": env.get("LLM_MODE") or ("fake" if gmail_mode == "demo" else "off"),
        "hf_token": _text(hf_raw, SECRET_ENV_NAMES["hf"], "token"),
        "google_secrets": google,
        "turnstile_secrets": turnstile,
        "gmail_connect": _parse_bool("GMAIL_CONNECT", env.get("GMAIL_CONNECT", "")),
        "gmail_connect_secrets": _gmail_connect_secrets(env),
        "google_standin_url": _standin_url(env),
        "image_standin_url": _hooked_standin_url(env, "IMAGE_STANDIN_URL"),
        "ai_standin_url": _hooked_standin_url(env, "AI_STANDIN_URL"),
        "connected_gmail_ai": env.get("CONNECTED_GMAIL_AI") or "off",
    }
    values["help_url"], values["help_app_key"] = _help_settings(env)
    for field, name in (
        ("runner_delivery", "RUNNER_DELIVERY"),
        ("inbox_max_threads", "INBOX_MAX_THREADS"),
        ("run_timeout_minutes", "RUN_TIMEOUT_MINUTES"),
        ("runner_max_fires_per_hour", "RUNNER_MAX_FIRES_PER_HOUR"),
        ("runner_max_concurrent_runs", "RUNNER_MAX_CONCURRENT_RUNS"),
        ("llm_model", "LLM_MODEL"),
        ("fresh_start_demo_limit", "FRESH_START_DEMO_LIMIT"),
        ("fresh_start_daily_limit", "FRESH_START_DAILY_LIMIT"),
        ("hosted_ai_daily_usd", "HOSTED_AI_DAILY_USD"),
        ("hosted_ai_daily_usd_all", "HOSTED_AI_DAILY_USD_ALL"),
        ("signup_alert_per_hour", "SIGNUP_ALERT_PER_HOUR"),
    ):
        if env.get(name):
            values[field] = env[name]

    try:
        config = Config(**values)
    except ValidationError as exc:
        # Field names and error kinds only: the input values may be secrets.
        problems = ", ".join(sorted({".".join(str(p) for p in e["loc"]) + f" ({e['type']})" for e in exc.errors()}))
        raise ConfigError(f"invalid settings: {problems}") from None

    if config.test_hooks and config.gmail_mode == "real":
        raise ConfigError("TEST_HOOKS=1 is refused when GMAIL_MODE=real")
    if config.gmail_mode == "real" and config.runner_mode == "demo":
        raise ConfigError("GMAIL_MODE=real is refused with RUNNER_MODE=demo")
    if config.gmail_connect and config.gmail_connect_secrets is None:
        raise ConfigError("GMAIL_CONNECT=1 needs WINNOWBOX_GMAIL_CONNECT")
    if config.gmail_connect and config.test_hooks and config.google_standin_url is None:
        raise ConfigError("TEST_HOOKS=1 is refused with GMAIL_CONNECT=1 and the real Google")
    if config.gmail_mode == "real" and config.llm_mode == "fake":
        raise ConfigError("GMAIL_MODE=real is refused with LLM_MODE=fake")
    return config


def config_for(config: Config, *, is_owner: bool, connected: bool = False) -> Config:
    """What one person's requests may use. The owner gets the deployed settings. Everyone else gets the sample
    mailbox and the sample runner, and no secrets at all, whatever the deployment is connected to.

    ``connected``: somebody who connected their own Gmail. Their mail is real, so nothing made-up may act on it, and no
    AI reads it: the runner and the model are off. The only key they get is one derived for their checkpoints."""
    if is_owner:
        return config
    core = CoreSecrets()
    if connected and config.core.session_key:
        key = hmac.new(config.core.session_key.encode(), b"connected mailbox checkpoints", hashlib.sha256)
        core = CoreSecrets(session_key=key.hexdigest())
    return config.model_copy(
        update={
            "gmail_mode": "real" if connected else "demo",
            "runner_mode": "disabled" if connected else "demo",
            "runner_delivery": "callback",
            "database_url": "",
            "request_database_url": None,
            "auth_database_url": None,
            "core": core,
            "gmail_secrets": None,
            "claude_secrets": None,
            "stripe_secrets": None,
            "hf_token": None,
            "google_secrets": None,
            "turnstile_secrets": None,
            "help_url": "",
            "help_app_key": None,
            "gmail_connect_secrets": None,
            "skills_ai": False,  # the model reads the owner's mail only
            **({"llm_mode": "off"} if connected else {}),
        }
    )


def get_config(request: Request) -> Config:
    """FastAPI dependency: the signed-in person's config (``config_for``). With nobody signed in, a stranger's."""
    user = getattr(request.state, "user", None)
    connected = getattr(request.state, "mailbox", None) is not None  # set by app/api/common.py load_mailbox
    return config_for(request.app.state.config, is_owner=user is not None and user.is_owner, connected=connected)
