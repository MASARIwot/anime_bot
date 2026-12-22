"""Guard the OVH deploy SSH step against agent keys being silently ignored.

The workflow loads the deploy key into ssh-agent and never writes it to disk.
``IdentitiesOnly=yes`` without ``-i`` / ``IdentityFile`` makes OpenSSH skip
that agent key, so the VPS only sees password attempts.
"""

from __future__ import annotations

import re
from pathlib import Path

WORKFLOW = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "deploy-ovh.yml"

_COMMAND_START = re.compile(r"^\s*(ssh|scp)\s")
_IDENTITIES_ONLY = re.compile(r"IdentitiesOnly\s*[= ]\s*yes", re.IGNORECASE)
_EXPLICIT_IDENTITY = re.compile(r"(?:^|\s)-i\s*\S|IdentityFile", re.IGNORECASE)


def ssh_invocations(text: str) -> list[tuple[str, str]]:
    """Return (program, logical command) for each ssh/scp line, joining ``\\`` continuations."""
    lines = text.splitlines()
    found: list[tuple[str, str]] = []
    for index, line in enumerate(lines):
        match = _COMMAND_START.match(line)
        if not match:
            continue
        parts = [line]
        while parts[-1].rstrip().endswith("\\") and index + 1 < len(lines):
            index += 1
            parts.append(lines[index])
        found.append((match.group(1), " ".join(part.strip().rstrip("\\") for part in parts)))
    return found


def agent_key_blocked(command: str) -> bool:
    return bool(_IDENTITIES_ONLY.search(command)) and not _EXPLICIT_IDENTITY.search(command)


def test_deploy_workflow_has_ssh_and_scp_invocations() -> None:
    programs = {program for program, _ in ssh_invocations(WORKFLOW.read_text(encoding="utf-8"))}
    assert programs == {"ssh", "scp"}


def test_deploy_ssh_commands_offer_agent_key() -> None:
    blocked = [
        command
        for _, command in ssh_invocations(WORKFLOW.read_text(encoding="utf-8"))
        if agent_key_blocked(command)
    ]
    assert blocked == [], "IdentitiesOnly=yes without -i/IdentityFile ignores the ssh-agent deploy key"


def test_checker_flags_identities_only_without_identity() -> None:
    broken = (
        '          scp -o IdentitiesOnly=yes \\\n'
        '            docker-compose.yml \\\n'
        '            "${SSH_USER}@${SSH_HOST}:${DEPLOY_PATH}/docker-compose.yml"\n'
        '          ssh -o IdentitiesOnly=yes "${SSH_USER}@${SSH_HOST}" \\\n'
        '            "set -euo pipefail"\n'
    )
    assert [agent_key_blocked(command) for _, command in ssh_invocations(broken)] == [True, True]

    explicit = '          ssh -o IdentitiesOnly=yes -i ~/.ssh/deploy_key "${SSH_USER}@${SSH_HOST}" true\n'
    assert [agent_key_blocked(command) for _, command in ssh_invocations(explicit)] == [False]
