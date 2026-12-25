"""WHICH FOLDER the agent really runs in, on the host it leaves and on the next.

Claude Code files a conversation under the folder it was started in. When
``spec.workdir`` is the main checkout of a git repository, that folder is not
``spec.workdir``: every start gives the agent its own linked worktree and records
it in ``runtime/<agent>/worktree-owner.json`` (:mod:`._worktree_policy`).

THE SOURCE is read from that record, because it says what the last start did.

THE TARGET is asked. ``sac agents start`` there calls
``enforce_task_worktree_policy``, so the same function is run on the target with
``provision=False``: it creates
nothing, and it names the folder the start will use, or why the start would
refuse. The name is a hash of the agent name, so both hosts usually get the same
folder below their repository; asking also covers the other cases (an older
worktree that is adopted, a workdir that is itself a worktree, a repository that
lives elsewhere).

``repo_root`` is the MAIN checkout. Claude Code keeps ``memory/`` in the project
folder of the main checkout and shares it between the worktrees, so that folder
has to be known as well.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from ._relocate_probe_shell import SAC_PYTHON
from ._relocate_shell import Shell, one_marked, quote
from ._relocate_spec_reads import spec_body
from ._worktree_policy import _OWNER_FILE, WorktreePolicyError, _read_owner

__all__ = [
    "AgentCwd",
    "plan_target_cwd",
    "read_local_worktree",
    "read_worktree",
    "runtime_dir",
]

MARK_STATE = "TX-STATE="
MARK_OWNER = "TX-OWNER="
MARK_CWD = "TX-CWD="
MARK_ROOT = "TX-ROOT="
MARK_REFUSED = "TX-REFUSED="

_ABSENT = "(absent)"


@dataclass(frozen=True)
class AgentCwd:
    """The agent's folder, or ``problem``: why it cannot be used, and what to do."""

    path: str = ""
    repo_root: str = ""
    problem: str = ""


def _gone(path: str) -> str:
    return (
        f"the agent last ran in its own worktree {path}, and that folder does not "
        "exist any more. Its conversation is filed under that folder. Bring the "
        "worktree back (`sac agents restore-worktree NAME --expected-tip COMMIT "
        "--dry-run`), then run the relocation again"
    )


def _recorded_path(record: dict) -> str:
    path = record.get("worktree")
    return path if isinstance(path, str) else ""


def read_local_worktree(state_dir: Path) -> AgentCwd | None:
    """The recorded worktree, read on this machine. ``None``: there is no record."""
    owner_file = state_dir / _OWNER_FILE
    try:
        record = _read_owner(owner_file)
    except WorktreePolicyError as exc:
        return AgentCwd(problem=f"{exc}. Repair that file, then run again")
    if record is None:
        return None
    path = _recorded_path(record)
    if not path:
        return AgentCwd(problem=f"{owner_file} names no worktree; repair that file")
    return AgentCwd(path=path, problem="" if Path(path).is_dir() else _gone(path))


def runtime_dir(
    shell: Shell, agent: str, *, exec_fn: Callable[..., dict] | None = None
) -> str | None:
    """``runtime/<agent>`` on ``shell``, honouring sac's own override there."""
    body = (
        f"printf '{MARK_STATE}%s\\n' "
        '"${SCITEX_AGENT_CONTAINER_RUNTIME_DIR:-$HOME/.scitex/agent-container/runtime}"'
    )
    base = one_marked(shell.run(body, exec_fn=exec_fn), MARK_STATE)
    return f"{base.rstrip('/')}/{agent}" if base else None


def read_worktree(
    shell: Shell, agent: str, *, exec_fn: Callable[..., dict] | None = None
) -> AgentCwd | None:
    """:func:`read_local_worktree`, asked of ``shell``, plus the main checkout."""
    unread = AgentCwd(
        problem=f"the worktree record of {agent} on {shell.host} was not read; "
        "check the connection to that host and the file, then run again"
    )
    state_dir = runtime_dir(shell, agent, exec_fn=exec_fn)
    if state_dir is None:
        return unread
    owner = quote(f"{state_dir}/{_OWNER_FILE}")
    # A JSON text has no line break inside a string, so it fits on one line.
    body = (
        f"if [ -f {owner} ]; then\n"
        f"  printf '{MARK_OWNER}%s\\n' \"$(tr -d '\\n' < {owner} 2>/dev/null)\"\n"
        f"else\n"
        f"  printf '{MARK_OWNER}{_ABSENT}\\n'\n"
        f"fi"
    )
    raw = one_marked(shell.run(body, exec_fn=exec_fn), MARK_OWNER)
    if raw == _ABSENT:
        return None
    try:
        record = json.loads(raw or "")
    except ValueError:
        return unread
    path = _recorded_path(record) if isinstance(record, dict) else ""
    if not path:
        return unread
    body = (
        f"if cd {quote(path)} 2>/dev/null; then\n"
        f"  printf '{MARK_CWD}%s\\n' \"$(pwd -P)\"\n"
        f"  __c=$(git rev-parse --git-common-dir 2>/dev/null) && "
        f'__c=$(cd "$__c" && pwd -P) && '
        f'printf \'{MARK_ROOT}%s\\n\' "$(dirname "$__c")"\n'
        f"else\n"
        f"  printf '{MARK_CWD}{_ABSENT}\\n'\n"
        f"fi"
    )
    run = shell.run(body, exec_fn=exec_fn)
    cwd = one_marked(run, MARK_CWD)
    if cwd == _ABSENT:
        return AgentCwd(path=path, problem=_gone(path))
    root = one_marked(run, MARK_ROOT)
    if not cwd or not root:
        return AgentCwd(
            path=path,
            problem=f"{path} on {shell.host} could not be read as a git worktree; "
            "look at it with `git status` there, then run again",
        )
    return AgentCwd(path=cwd, repo_root=root)


#: Run by the target's own sac. Only names what a start would do; creates nothing.
_PLAN_PY = f"""
import json, sys
from types import SimpleNamespace as NS
q = json.loads(sys.argv[1])
try:
    from scitex_agent_container._lifecycle import _worktree_policy
    agent = NS(
        name=q["name"],
        kind=q["kind"],
        workdir=q["workdir"],
        expanded_workdir=q["workdir"],
        worktree=NS(authority_branch=q["authority_branch"]),
    )
    _worktree_policy.enforce_task_worktree_policy(agent, provision=False)
    plan = agent._worktree_plan
except Exception as exc:
    print("{MARK_REFUSED}" + " ".join(f"{{type(exc).__name__}}: {{exc}}".split()))
else:
    print("{MARK_ROOT}" + (plan.primary_repo_root or plan.repo_root))
    print("{MARK_CWD}" + plan.resolved_workdir)
"""


def plan_target_cwd(
    shell: Shell,
    agent: str,
    spec: dict,
    *,
    exec_fn: Callable[..., dict] | None = None,
) -> AgentCwd:
    """The folder ``sac agents start`` on ``shell`` will run this agent in."""
    body = spec_body(spec)
    worktree = body.get("worktree")
    question = {
        "name": agent,
        "kind": str(spec.get("kind") or "Agent"),
        "workdir": str(body.get("workdir") or ""),
        "authority_branch": str(
            (worktree.get("authority_branch") if isinstance(worktree, dict) else "")
            or ""
        ),
    }
    run = shell.run(
        f'{SAC_PYTHON}\n"$py" -c {quote(_PLAN_PY)} {quote(json.dumps(question))}',
        exec_fn=exec_fn,
    )
    refused = one_marked(run, MARK_REFUSED)
    if refused:
        return AgentCwd(
            problem=f"`sac agents start` on {shell.host} would refuse the agent's "
            f"folder: {refused}. Settle that on {shell.host}, then run again"
        )
    cwd, root = one_marked(run, MARK_CWD), one_marked(run, MARK_ROOT)
    if not cwd or not root:
        tail = (run.stderr.strip().splitlines() or ["no output"])[-1]
        return AgentCwd(
            problem=f"sac on {shell.host} did not say which folder it would start "
            f"the agent in ({tail[:200]}). Check `sac --version` there"
        )
    return AgentCwd(path=cwd, repo_root=root)
