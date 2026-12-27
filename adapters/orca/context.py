"""Orca's small context bridge for the reusable recall policy."""

from __future__ import annotations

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
    if context_role(environ) != "child":
        return args
    end = args.index("--") if "--" in args else len(args)
    # Skip global options and their values before determining the subcommand.
    pos = 0
    while pos < end:
        option, equals, _ = args[pos].partition("=")
        if option in ("--root", "--vault"):
            pos += 1 if equals else 2
        elif option == "--json":
            pos += 1
        else:
            break
    if pos < end:
        first = args[pos]
        supports_access = first in ("status", "query", "list", "show", "check")
        default_list = first.startswith("-") and first not in ("-h", "--help")
        if not (supports_access or default_list):
            return args
    options = {arg.partition("=")[0] for arg in args[:end]}
    defaults = []
    if not options.intersection(("--role", "--context-role")):
        defaults.extend(("--role", "child"))
    if not options.intersection(("--scope", "--context-scope")):
        defaults.extend(("--scope", "current"))
    return [*args[:end], *defaults, *args[end:]]
