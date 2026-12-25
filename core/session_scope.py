"""Resolve host context identity and role for recall isolation.

The host must mark controller sub-chats explicitly.  An unmarked process keeps
the historical main-chat behaviour so existing standalone use remains a global
recall surface.  Orca can set ``AGENT_CORE_CONTEXT_ROLE=child`` (or one of the
supported aliases) when it starts a controller sub-chat.
"""

from __future__ import annotations

import os
import re


_SESSION_KEYS = (
    "AGENT_CORE_CONTEXT_SCOPE",
    "ORCA_CONTEXT_SCOPE",
    "CONTEXT_SCOPE",
    "CODEX_CONTEXT_SCOPE",
    "ORCA_CHAT_ID",
    "ORCA_AGENT_SESSION_ID",
    "CODEX_SESSION_ID",
)
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,255}$")
_ROLE_KEYS = (
    "AGENT_CORE_CONTEXT_ROLE",
    "ORCA_CONTEXT_ROLE",
    "ORCA_CHAT_ROLE",
)
_CHILD_FLAGS = ("AGENT_CORE_SUBCHAT", "ORCA_SUBCHAT", "ORCA_IS_SUBCHAT")
_CHILD_ROLES = {"child", "subchat", "sub-chat", "worker", "controller", "agent"}
_MAIN_ROLES = {"main", "root", "parent", "primary", "chat"}


def current_scope(environ: dict[str, str] | None = None) -> str | None:
    """Return a stable, non-secret scope identifier for this host session."""

    environ = os.environ if environ is None else environ
    for key in _SESSION_KEYS:
        value = environ.get(key, "").strip()
        if value and _SAFE_ID.fullmatch(value):
            if key in ("AGENT_CORE_CONTEXT_SCOPE", "ORCA_CONTEXT_SCOPE", "CONTEXT_SCOPE",
                       "CODEX_CONTEXT_SCOPE"):
                return value
            return f"{key.lower()}:{value}"
    return None


def context_role(environ: dict[str, str] | None = None) -> str:
    """Return ``main`` or ``child`` for the current host context.

    Unknown role values deliberately resolve to ``main``.  A host that wants
    isolation must opt in with an explicit child marker instead of relying on
    a guessed session-id convention.
    """

    environ = os.environ if environ is None else environ
    for key in _ROLE_KEYS:
        value = environ.get(key, "").strip().casefold()
        if value in _CHILD_ROLES:
            return "child"
        if value in _MAIN_ROLES:
            return "main"
    for key in _CHILD_FLAGS:
        value = environ.get(key, "").strip().casefold()
        if value in {"1", "true", "yes", "on", "child", "subchat"}:
            return "child"
    return "main"
