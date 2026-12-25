"""Orca's small context bridge for the reusable recall policy."""

from __future__ import annotations

import os
from typing import Iterable

from core.session_scope import context_role, current_scope


def host_context(environ: dict[str, str] | None = None) -> dict[str, str | None]:
    """Return the context identity Orca should attach to a task receipt."""

    return {
        "context_role": context_role(environ),
        "context_scope": current_scope(environ),
    }


def recall_arguments(argv: Iterable[str], environ: dict[str, str] | None = None) -> list[str]:
    """Apply Orca's child-chat default without overriding an explicit request."""

    args = list(argv)
    has_role = "--role" in args or "--context-role" in args
    has_scope = "--scope" in args
    role = context_role(environ)
    if role == "child" and not has_role:
        args.extend(("--role", "child"))
    if role == "child" and not has_scope:
        args.extend(("--scope", "current"))
    return args
