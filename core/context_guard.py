#!/usr/bin/env python3
"""Validate the repository boundary used for a requirement report.

This is an attribution gate for the active requirement. It does not prevent
the main chat from recalling other sessions. Recalled material remains
unverified until the repository, branch, and commit are checked here.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path


class BoundaryError(ValueError):
    """The repository boundary cannot support an attribution decision."""


@dataclass(frozen=True)
class Boundary:
    """Requirement-to-repository identity used for cross-scope authorization."""

    requirement: str
    workspace: Path
    repo: Path
    expected_branch: str
    expected_commit: str


_FULL_SHA = re.compile(r"^[0-9a-fA-F]{40}$")


def git(repo: Path, *args: str) -> str:
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), *args],
            check=False,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
    except OSError as exc:
        raise BoundaryError(f"git {' '.join(args)} unavailable in {repo}: {exc}") from exc
    if result.returncode:
        message = result.stderr.strip() or result.stdout.strip()
        raise BoundaryError(f"git {' '.join(args)} failed in {repo}: {message}")
    return result.stdout.strip()


def verify_boundary(boundary: Boundary) -> dict[str, object]:
    """Verify the requirement, workspace, repository, branch and exact HEAD."""

    if not isinstance(boundary.requirement, str) or not boundary.requirement.strip():
        raise BoundaryError("requirement id is required")
    if not isinstance(boundary.expected_branch, str) or not boundary.expected_branch.strip():
        raise BoundaryError("expected branch is required")
    if not isinstance(boundary.expected_commit, str) or not _FULL_SHA.fullmatch(boundary.expected_commit):
        raise BoundaryError("expected commit must be a full 40-character SHA")

    workspace = Path(boundary.workspace).expanduser().resolve()
    repo = Path(boundary.repo).expanduser().resolve()
    if not workspace.is_dir():
        raise BoundaryError(f"workspace does not exist: {workspace}")
    if not repo.is_dir():
        raise BoundaryError(f"repo does not exist: {repo}")
    try:
        repo.relative_to(workspace)
    except ValueError as exc:
        raise BoundaryError(f"repo is outside declared workspace: {repo}") from exc

    top_level = Path(git(repo, "rev-parse", "--show-toplevel")).resolve()
    try:
        top_level.relative_to(workspace)
    except ValueError as exc:
        raise BoundaryError(f"git repository root is outside declared workspace: {top_level}") from exc
    branch = git(repo, "branch", "--show-current")
    commit = git(repo, "rev-parse", "HEAD")
    changed = git(repo, "status", "--short").splitlines()

    if branch != boundary.expected_branch:
        raise BoundaryError(
            f"branch mismatch for {boundary.requirement}: expected {boundary.expected_branch}, "
            f"got {branch or '(detached)'}"
        )
    if commit != boundary.expected_commit.lower():
        raise BoundaryError(
            f"commit mismatch for {boundary.requirement}: expected {boundary.expected_commit}, got {commit}"
        )

    return {
        "schema": "requirement-boundary.v1",
        "requirement": boundary.requirement,
        "workspace": str(workspace),
        "repo": str(repo),
        "repo_root": str(top_level),
        "branch": branch or None,
        "head": commit,
        "dirty": bool(changed),
        "changed": changed,
        "verified": True,
    }


def verify(args: argparse.Namespace) -> dict[str, object]:
    """Compatibility wrapper for the boundary CLI."""

    expected_branch = args.expected_branch or ""
    expected_commit = args.expected_commit or ""
    return verify_boundary(Boundary(
        requirement=args.requirement,
        workspace=Path(args.workspace),
        repo=Path(args.repo),
        expected_branch=expected_branch,
        expected_commit=expected_commit,
    ))


def authorize_cross_scope(*, requirement: str, workspace: str | Path, repo: str | Path,
                          expected_branch: str, expected_commit: str) -> dict[str, object]:
    """Return a receipt that explicitly authorizes a cross-scope read.

    Authorization is intentionally coupled to a fresh boundary check.  Callers
    should retain the returned receipt with the recall result so the source
    context can be audited without exposing host credentials or raw messages.
    """

    receipt = verify_boundary(Boundary(
        requirement=requirement,
        workspace=Path(workspace),
        repo=Path(repo),
        expected_branch=expected_branch,
        expected_commit=expected_commit,
    ))
    return {"kind": "cross-scope", **receipt}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--requirement", required=True, help="requirement or issue id")
    parser.add_argument("--workspace", required=True, help="declared requirement workspace")
    parser.add_argument("--repo", required=True, help="repository inside the declared workspace")
    parser.add_argument("--expected-branch", help="branch that the report is allowed to use")
    parser.add_argument("--expected-commit", help="exact HEAD allowed to support the report")
    args = parser.parse_args()
    try:
        receipt = verify(args)
    except BoundaryError as exc:
        print(
            json.dumps(
                {"schema": "requirement-boundary.v1", "verified": False, "error": str(exc)},
                ensure_ascii=False,
            )
        )
        return 2
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
