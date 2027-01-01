"""Provision and gate agent-owned worktrees through the in-process policy engine.

SAC owns lifecycle mechanics and the worktree policy itself: every
allow/deny decision is computed by :mod:`._worktree_policy_engine` from the
bundled manifest plus real Git inspection. An explicit external CLI path
remains supported for operators who keep their own policy executable.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any, Mapping

import scitex_logging as slogging

from .._runtime_paths import runtime_base_dir
from ._git_read import read_git
from ._worktree_identity import (
    CHECKOUT_FILE,
    UnsafeToken,
    bind,
    branch_at_creation,
    new_id,
    points_back,
    read_checkout_id,
    read_id,
    rewritten_since_creation,
)
from ._worktree_policy_engine import WorktreePolicyError, _open_changes
from ._worktree_policy_engine import invoke as _engine_invoke

__all__ = [
    "DEFAULT_WORKTREE_POLICY_CLI",
    "WorktreePlan",
    "WorktreePolicyError",
    "WorktreePolicyProof",
    "check_task_worktree_policy",
    "enforce_task_worktree_policy",
    "plan_task_worktree",
    "refresh_task_worktree_owner",
    "worktree_policy_artifact",
]

logger = slogging.getLogger(__name__)

PolicyCLI = Path | str | tuple[str, ...]
# Legacy external-CLI location, kept as an explicit opt-in for operators who
# maintain their own policy executable. The default path is the in-process
# engine; nothing resolves this constant unless a caller passes it as
# ``cli_path``.
DEFAULT_WORKTREE_POLICY_CLI = (
    sys.executable,
    str(
        Path(__file__).resolve().parent.parent / "_worktree_policy_cli" / "__main__.py"
    ),
)
_SHA256_LENGTH = 64
_OWNER_FILE = "worktree-owner.json"


@dataclass(frozen=True)
class WorktreePlan:
    authored_workdir: str
    resolved_workdir: str
    repo_root: str
    branch: str
    action: str
    owner_file: str
    primary_repo_root: str = ""
    owner_repo_root: str = ""
    git_dir: str = ""
    worktree_id: str = ""


@dataclass(frozen=True)
class WorktreePolicyProof:
    policy_id: str
    schema_version: int
    policy_sha256: str
    projection_sha256: str
    repo_root: str
    branch: str
    surface: str
    authored_workdir: str = ""
    resolved_workdir: str = ""
    worktree_action: str = "reuse-explicit"

    def as_artifact(self) -> dict[str, str | int]:
        return dict(vars(self))


def _diagnostic(stderr: str) -> str:
    return stderr.strip() or "no diagnostic on stderr"


def _invoke(cli: PolicyCLI, args: list[str], *, timeout_s: float) -> dict[str, Any]:
    command = list(cli) if isinstance(cli, tuple) else [str(Path(cli).expanduser())]
    try:
        result = subprocess.run(
            [*command, *args],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=timeout_s,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorktreePolicyError(
            f"worktree policy CLI unavailable at {cli}: {exc}"
        ) from exc
    try:
        payload = json.loads(result.stdout)
    except (json.JSONDecodeError, TypeError) as exc:
        raise WorktreePolicyError(
            f"worktree policy CLI returned invalid JSON for {' '.join(args)}: "
            f"{_diagnostic(result.stderr)}"
        ) from exc
    if not isinstance(payload, dict):
        raise WorktreePolicyError("worktree policy CLI JSON must be an object")
    if result.returncode != 0:
        reason = str(payload.get("reason") or payload.get("error") or "").strip()
        raise WorktreePolicyError(
            f"worktree policy refused task launch (exit {result.returncode}): "
            f"{reason or _diagnostic(result.stderr)}"
        )
    if payload.get("allowed") is not True:
        raise WorktreePolicyError(
            "worktree policy CLI exited successfully without an explicit allow"
        )
    return payload


def _dispatch(
    cli: Path | None,
    args: list[str],
    *,
    timeout_s: float,
    authority_branch: str | None = None,
) -> dict[str, Any]:
    """Run one policy verb: in-process engine by default, external CLI if given.

    ``authority_branch`` carries the per-project ``spec.worktree``
    override (``None`` = manifest default). It is only attached to the
    verbs that decide against the authority branch (``assert-context``,
    ``check-shell``); other verbs do not read it. An external CLI cannot
    honor the override, so combining the two fails loud instead of
    silently enforcing the wrong branch.
    """
    if cli is None:
        if authority_branch and args and args[0] in ("assert-context", "check-shell"):
            args = [*args, "--authority-branch", authority_branch]
        return _engine_invoke(args)
    if authority_branch:
        raise WorktreePolicyError(
            "spec.worktree.authority_branch "
            f"{authority_branch!r} requires the in-process policy engine; "
            f"an external policy CLI ({cli}) cannot honor it"
        )
    return _invoke(cli, args, timeout_s=timeout_s)


def _config_authority_branch(config: Any) -> str | None:
    """Per-project authority-branch override, or ``None`` for the default.

    Reads ``config.worktree.authority_branch`` (``spec.worktree``); blank
    or absent means "no opinion" and the manifest default applies, so the
    operator workflow does not change unless a spec opts in.
    """
    spec = getattr(config, "worktree", None)
    value = getattr(spec, "authority_branch", "") if spec is not None else ""
    if value is None:
        return None
    if not isinstance(value, str):
        raise WorktreePolicyError(
            "spec.worktree.authority_branch must be a string, "
            f"got {type(value).__name__}"
        )
    return value.strip() or None


def _git(
    directory: Path, *args: str, check: bool = True
) -> subprocess.CompletedProcess:
    """Read from git without starting a program that the repository names."""
    try:
        result = read_git(directory, *args, timeout_s=10)
        result.stdout = os.fsdecode(result.stdout)
        result.stderr = os.fsdecode(result.stderr)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorktreePolicyError(
            f"git inspection failed in {directory}: {exc}"
        ) from exc
    if check and result.returncode != 0:
        raise WorktreePolicyError(
            f"git {' '.join(args)} failed in {directory}: {_diagnostic(result.stderr)}"
        )
    return result


def _add_worktree(repo: Path, *args: str) -> None:
    """``git worktree add``: the one call here that writes a checkout.

    Hooks and filters of the repository run as for anybody who calls it, because
    large files (LFS) only arrive through their filter. The repository is the one
    the spec names, never the checkout in question.
    """
    try:
        result = subprocess.run(
            ["git", "-C", str(repo), "worktree", "add", *args],
            check=False,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            timeout=10,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise WorktreePolicyError(f"git worktree add failed in {repo}: {exc}") from exc
    if result.returncode != 0:
        raise WorktreePolicyError(
            f"git worktree add {' '.join(args)} failed in {repo}: "
            f"{_diagnostic(result.stderr)}"
        )


def _sha256(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or len(value) != _SHA256_LENGTH:
        raise WorktreePolicyError(f"worktree policy result has no valid {key}")
    try:
        bytes.fromhex(value)
    except ValueError as exc:
        raise WorktreePolicyError(f"worktree policy result has no valid {key}") from exc
    return value


def _text(payload: Mapping[str, Any], key: str) -> str:
    value = payload.get(key)
    if not isinstance(value, str) or not value.strip():
        raise WorktreePolicyError(f"worktree policy result has no valid {key}")
    return value


def _slug(value: str) -> str:
    rendered = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    if not rendered:
        raise WorktreePolicyError("agent name cannot form a worktree identity")
    digest = hashlib.sha256(value.encode()).hexdigest()[:8]
    return f"{rendered[:48]}-{digest}"


def _owner_path(config: Any) -> Path:
    return runtime_base_dir() / str(config.name) / _OWNER_FILE


def _owner_record(config: Any, plan: WorktreePlan) -> dict[str, str]:
    claude = getattr(config, "claude", None)
    identity = {"git_dir": plan.git_dir, "worktree_id": plan.worktree_id}
    return {
        **{key: value for key, value in identity.items() if value},
        "agent": str(config.name),
        "spec": str(getattr(config, "config_path", "") or ""),
        "repo_root": plan.owner_repo_root or plan.repo_root,
        "worktree": plan.resolved_workdir,
        "branch": plan.branch,
        "session": str(getattr(claude, "session", "") or ""),
        "resume_id": str(getattr(claude, "resume_id", "") or ""),
        "incarnation": str(
            (getattr(config, "env", {}) or {}).get("SAC_INSTANCE_UUID", "")
        ),
    }


def _read_owner(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise WorktreePolicyError(
            f"cannot read worktree ownership {path}: {exc}"
        ) from exc
    if not isinstance(value, dict):
        raise WorktreePolicyError(f"worktree ownership {path} is not a JSON object")
    return value


def _write_owner(path: Path, record: Mapping[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(
        json.dumps(dict(record), sort_keys=True, indent=2) + "\n", encoding="utf-8"
    )
    temporary.replace(path)


def _dirty(repo: Path) -> list[str]:
    """The open changes. Raises when a file cannot be judged without its filter."""
    status = _open_changes(repo)
    found = [line for line in status.changes if line != "?? .worktrees/"]
    # Each submodule has its own settings, so each one is asked by itself.
    for entry in _git(repo, "ls-files", "-z", "--stage").stdout.split("\0"):
        if entry.startswith("160000 "):
            name = entry.partition("\t")[2]
            if (repo / name / ".git").exists() and _dirty(repo / name):
                found.append(f" m {name}")
    if status.unknown and not found:
        raise WorktreePolicyError(status.way_out())
    return found


def _assert_owner(config: Any, plan: WorktreePlan, *, allow_missing: bool) -> None:
    owner = _read_owner(Path(plan.owner_file))
    expected = _owner_record(config, plan)
    if owner is None and allow_missing:
        return
    if owner is None:
        raise WorktreePolicyError(
            f"worktree {plan.resolved_workdir} exists without SAC ownership; "
            "refusing to adopt or overwrite it. Put the record "
            f"{plan.owner_file} back or move that folder away, then start again"
        )
    # The branch is no part of the identity: an agent goes on to its next topic
    # branch inside its own worktree. Protected branches are refused elsewhere.
    for key in ("agent", "repo_root", "worktree"):
        if owner.get(key) != expected[key]:
            raise WorktreePolicyError(
                f"worktree ownership conflict at {plan.owner_file}: "
                f"{key}={owner.get(key)!r}, expected {expected[key]!r}. Find out "
                "whose worktree it is and correct that record, then start again"
            )


def _planned_from_authority(config: Any, info: Mapping[str, Any]) -> WorktreePlan:
    repo_root = Path(_text(info, "repo_root")).resolve()
    name = _slug(str(config.name))
    target = repo_root / ".worktrees" / f"sac-{name}"
    return WorktreePlan(
        authored_workdir=str(Path(str(config.expanded_workdir)).expanduser().resolve()),
        resolved_workdir=str(target),
        repo_root=str(repo_root),
        branch=f"feature/sac-{name}",
        action="reuse" if target.exists() else "create",
        owner_file=str(_owner_path(config)),
        primary_repo_root=str(repo_root),
    )


def _adoptable_agent_worktree(
    config: Any, repo_root: Path, owner: Mapping[str, Any] | None
) -> WorktreePlan | None:
    """Find a live ``sac-<slug>*`` worktree the plan can adopt.

    Older naming suffixed the directory/branch (``sac-<slug>-<suffix>``);
    the canonical plan only names ``sac-<slug>``. An existing checkout from
    the older naming is the agent's live directory — refusing the start
    strands it. Adoption requires: directory under ``repo/.worktrees/``
    starting with ``sac-<slug>``, a real linked worktree of this repo, and
    a branch starting with ``feature/sac-<slug>``. Once the ``owner`` record
    names the checkout, the agent may be on any other branch there.
    """
    name = _slug(str(config.name))
    prefix = f"sac-{name}"
    branch_prefix = f"feature/sac-{name}"
    worktrees_dir = repo_root / ".worktrees"
    if not worktrees_dir.is_dir():
        return None
    try:
        entries = sorted(worktrees_dir.iterdir())
    except OSError:
        return None
    for entry in entries:
        if entry.name == prefix or not entry.name.startswith(prefix + "-"):
            continue
        try:
            branch = _run_engine_git(entry, "branch")
        except WorktreePolicyError:
            continue
        recorded = owner is not None and (
            owner.get("agent") == str(config.name)
            and owner.get("worktree") == str(entry.resolve())
        )
        if not recorded and not branch.startswith(branch_prefix):
            continue
        try:
            common = _run_engine_git(entry, "common_dir")
            toplevel = _run_engine_git(entry, "toplevel")
        except WorktreePolicyError:
            continue
        if Path(toplevel).resolve() != entry.resolve():
            continue
        try:
            primary_common_raw = _run_engine_git(repo_root, "common_dir")
            primary_toplevel = _run_engine_git(repo_root, "toplevel")
        except WorktreePolicyError:
            continue
        primary_common = (Path(primary_toplevel) / primary_common_raw).resolve()
        if Path(common).resolve() != primary_common:
            continue
        try:
            surface = _run_engine_git(entry, "surface")
        except WorktreePolicyError:
            continue
        if surface != "linked-worktree":
            continue
        return WorktreePlan(
            authored_workdir=str(
                Path(str(config.expanded_workdir)).expanduser().resolve()
            ),
            resolved_workdir=str(entry.resolve()),
            repo_root=str(repo_root),
            branch=branch,
            action="reuse-adopted",
            owner_file=str(_owner_path(config)),
            primary_repo_root=str(repo_root),
        )
    return None


def _run_engine_git(directory: Path, what: str) -> str:
    """Minimal git inspection for adoption without a policy CLI."""
    mapping = {
        "branch": ("rev-parse", "--abbrev-ref", "HEAD"),
        "common_dir": ("rev-parse", "--git-common-dir"),
        "toplevel": ("rev-parse", "--show-toplevel"),
    }
    if what == "surface":
        git_dir = _git(directory, "rev-parse", "--git-dir").stdout.strip()
        common_dir = _git(directory, "rev-parse", "--git-common-dir").stdout.strip()
        resolved_git = (directory / git_dir).resolve()
        resolved_common = (directory / common_dir).resolve()
        return "linked-worktree" if resolved_git != resolved_common else "authority"
    args = mapping[what]
    return _git(directory, *args).stdout.strip()


def _primary_root_from_linked_context(info: Mapping[str, Any], authored: Path) -> str:
    """Map neutral common-dir metadata only after verifying both Git contexts."""
    common = Path(_text(info, "git_common_dir"))
    if not common.is_absolute():
        return ""
    common = common.resolve()
    checkout_root = Path(_text(info, "repo_root")).resolve()
    metadata = _git(
        authored, "rev-parse", "--show-toplevel", "--git-common-dir"
    ).stdout.splitlines()
    if len(metadata) != 2 or (
        Path(metadata[0]).resolve() != checkout_root
        or (authored / metadata[1]).resolve() != common
    ):
        raise WorktreePolicyError(
            "neutral linked-worktree metadata does not match its Git checkout"
        )
    if common.name != ".git":
        return ""
    primary = common.parent
    metadata = _git(
        primary, "rev-parse", "--show-toplevel", "--git-common-dir"
    ).stdout.splitlines()
    if len(metadata) != 2 or (
        Path(metadata[0]).resolve() != primary
        or (primary / metadata[1]).resolve() != common
    ):
        raise WorktreePolicyError(
            "neutral common-dir metadata does not match its primary Git root"
        )
    return str(primary)


def _branch_exists(plan: WorktreePlan) -> bool:
    return (
        _git(
            Path(plan.repo_root),
            "show-ref",
            "--verify",
            f"refs/heads/{plan.branch}",
            check=False,
        ).returncode
        == 0
    )


def _worktree_add_argv(plan: WorktreePlan, *, branch_exists: bool) -> list[str]:
    argv = ["git", "worktree", "add"]
    if branch_exists:
        return [*argv, plan.resolved_workdir, plan.branch]
    return [*argv, "-b", plan.branch, plan.resolved_workdir]


def _authorize_create(
    cli: Path | None,
    plan: WorktreePlan,
    *,
    branch_exists: bool,
    timeout_s: float,
    authority_branch: str | None = None,
) -> None:
    command = shlex.join(_worktree_add_argv(plan, branch_exists=branch_exists))
    result = _dispatch(
        cli,
        ["check-shell", "--cwd", plan.repo_root, "--command", command],
        timeout_s=timeout_s,
        authority_branch=authority_branch,
    )
    if result.get("decision") != "allow":
        raise WorktreePolicyError("worktree policy did not authorize provisioning")


def _admin_dir(worktree: Path) -> Path:
    """Git's own folder for this one worktree: ``.git/worktrees/NAME``."""
    found = _git(worktree, "rev-parse", "--absolute-git-dir").stdout.strip()
    return Path(found).resolve()


def _tokens(worktree: Path, admin: Path) -> tuple[str, str]:
    """The token in git's own folder and the one in the checkout."""
    if _git(worktree, "ls-files", "--", CHECKOUT_FILE).stdout.strip():
        raise WorktreePolicyError(
            f"{worktree / CHECKOUT_FILE} is tracked by git, so it proves nothing: "
            "every checkout of that commit has it. Run "
            f"`git -C {worktree} rm --cached {CHECKOUT_FILE}`, then start again"
        )
    try:
        return read_id(admin), read_checkout_id(worktree)
    except UnsafeToken as exc:
        raise WorktreePolicyError(
            f"{exc}. Look at it and move it away, then start again; the message of "
            "that start names the next step"
        ) from exc


def _bind(admin: Path, worktree: Path, token: str) -> None:
    try:
        bind(admin, worktree, token)
    except (OSError, UnsafeToken) as exc:
        raise WorktreePolicyError(
            f"cannot mark worktree {worktree} ({admin}): {exc}. "
            "Make both folders writable, then start again"
        ) from exc


def _with_identity(plan: WorktreePlan) -> WorktreePlan:
    """The plan with the token of its worktree. Writes the token when missing.

    Only for a worktree that the caller has accepted.
    """
    worktree = Path(plan.resolved_workdir)
    admin = _admin_dir(worktree)
    in_git, in_checkout = _tokens(worktree, admin)
    token = in_git if in_git and in_checkout in ("", in_git) else new_id()
    _bind(admin, worktree, token)
    return replace(plan, git_dir=str(admin), worktree_id=token)


def _how_to_approve(plan: WorktreePlan) -> str:
    agent = Path(plan.owner_file).parent.name
    target = plan.resolved_workdir
    return (
        f"Look at what {target} holds. If it is the agent's own, run `sac agents "
        f"restore-worktree {agent} --expected-tip $(git -C {target} rev-parse HEAD)` "
        "and approve the receipt with --yes --receipt-sha256. Otherwise move it "
        "back to where it belongs and run `git worktree prune`. Then start again"
    )


def _assert_same_worktree(
    plan: WorktreePlan, owner: Mapping[str, Any], *, made: str
) -> None:
    """Refuse when the worktree at the path is not the one of the owner record.

    ``made`` is the branch SAC made it on, ``""`` for one that the spec names.
    """
    target = Path(plan.resolved_workdir)
    admin = _admin_dir(target)
    in_git, in_checkout = _tokens(target, admin)
    recorded = _recorded_id(owner)
    if recorded:
        wrong = [
            f"the token in {place} is {'missing' if not token else 'another one'}"
            for place, token in ((admin, in_git), (target, in_checkout))
            if token != recorded
        ]
        if wrong:
            raise WorktreePolicyError(
                f"another worktree stands at {target} than the one that "
                f"{plan.owner_file} records: {' and '.join(wrong)}. "
                + _how_to_approve(plan)
            )
    if not points_back(admin, target):
        raise WorktreePolicyError(
            f"git knows the worktree at {target} ({admin}) under another path. If "
            "it is the agent's own, run "
            f"`git -C {plan.primary_repo_root or plan.repo_root} worktree repair "
            f"{target}`; otherwise move it back to where it belongs. Then start again"
        )
    if recorded:
        return
    # A record from before the token: accepted once, if git's files prove it.
    doubts = []
    if in_checkout and in_checkout != in_git:
        doubts.append("it carries the token of another worktree")
    if rewritten_since_creation(admin, target):
        doubts.append(f"{target / '.git'} was written again after the creation")
    if made:
        if admin.name != target.name:
            doubts.append(f"git keeps it in {admin}")
        if branch_at_creation(admin) != made:
            doubts.append(f"git's log does not show that it was created on {made}")
    elif admin.name != target.name and plan.branch != owner.get("branch"):
        doubts.append(f"git keeps it in {admin} and it is on another branch")
    if doubts:
        raise WorktreePolicyError(
            f"nothing proves that the worktree at {target} is the one the agent had: "
            f"{'; '.join(doubts)}. " + _how_to_approve(plan)
        )


def _recorded_id(owner: Mapping[str, Any] | None) -> str:
    return str((owner or {}).get("worktree_id") or "")


def _as_checked_out(
    cli: Path | None,
    plan: WorktreePlan,
    owner: Mapping[str, Any] | None,
    info: Mapping[str, Any],
    *,
    log: bool,
    timeout_s: float,
    authority_branch: str | None = None,
) -> WorktreePlan:
    """The plan for an owned worktree, naming the branch it really is on.

    The caller has compared the owner record; this proves that the worktree at
    that path is the one the record means. It is only read: never switched,
    reset or stashed.
    """
    target = plan.resolved_workdir
    found = _dispatch(
        cli,
        ["inspect", "--repo", target],
        timeout_s=timeout_s,
        authority_branch=authority_branch,
    )
    move_away = (
        "Look at what it holds and move that folder away, run "
        f"`git -C {plan.repo_root} worktree prune`, then start again"
    )
    if _text(found, "git_common_dir") != _text(info, "git_common_dir"):
        raise WorktreePolicyError(
            f"owned worktree {target} belongs to another repository than "
            f"{plan.repo_root}. {move_away}"
        )
    if _text(found, "surface") != "linked-worktree":
        raise WorktreePolicyError(
            f"{target} is not a linked worktree of {plan.repo_root}. {move_away}"
        )
    branch = _text(found, "branch")
    made = f"feature/{Path(target).name}"  # folder and branch are made as a pair
    if branch == "HEAD":
        raise WorktreePolicyError(
            f"owned worktree {target} has no branch checked out (detached HEAD), "
            "so new commits would belong to no branch. Finish or abort a rebase "
            f"there, or run `git -C {target} switch -c fix/NAME`, then start again"
        )
    if branch != made:
        try:
            _dispatch(
                cli,
                ["assert-context", "--repo", target, "--intent", "edit"],
                timeout_s=timeout_s,
                authority_branch=authority_branch,
            )
        except WorktreePolicyError as exc:
            raise WorktreePolicyError(
                f"owned worktree {target} is on branch {branch!r}: {exc}. Change to a "
                f"topic branch there, for example `git -C {target} switch -c "
                "fix/NAME`, then start again"
            ) from exc
    _assert_same_worktree(plan, owner or {}, made=made)
    if branch == made:
        return plan
    if log:
        logger.info(
            "worktree %s is on branch %s, not on %s; starting with it as it is",
            target,
            branch,
            made,
        )
    return replace(plan, branch=branch)


def _apply_runtime_workdir(config: Any, plan: WorktreePlan) -> None:
    config.workdir = plan.resolved_workdir
    setattr(config, "_worktree_plan", plan)


def plan_task_worktree(
    config: Any,
    *,
    provision: bool,
    cli_path: Path | str | None = None,
    timeout_s: float = 10.0,
) -> WorktreePlan | None:
    """Resolve, optionally provision, and select the task's linked worktree.

    ``cli_path=None`` (default) decides in-process; pass an executable path
    to keep using an external policy CLI.
    """
    if str(getattr(config, "kind", "Agent")) == "AgentProxy":
        return None
    cli = Path(cli_path).expanduser() if cli_path is not None else None
    authority_branch = _config_authority_branch(config)
    authored = Path(str(config.expanded_workdir)).expanduser().resolve()
    info = _dispatch(
        cli,
        ["inspect", "--repo", str(authored)],
        timeout_s=timeout_s,
        authority_branch=authority_branch,
    )
    surface = _text(info, "surface")
    if surface == "linked-worktree":
        primary_repo_root = _primary_root_from_linked_context(info, authored)
        owner_file = _owner_path(config)
        owner = _read_owner(owner_file)
        # Primary provisioning and explicit adoption name the same checkout
        # differently. Retain an existing primary-root owner only when the
        # neutral common-dir and both real Git contexts proved that identity.
        owner_repo_root = (
            primary_repo_root
            if primary_repo_root
            and owner is not None
            and owner.get("repo_root") == primary_repo_root
            else ""
        )
        plan = WorktreePlan(
            authored_workdir=str(authored),
            resolved_workdir=str(authored),
            repo_root=_text(info, "repo_root"),
            branch=_text(info, "branch"),
            action="reuse-explicit",
            owner_file=str(owner_file),
            primary_repo_root=primary_repo_root,
            owner_repo_root=owner_repo_root,
        )
        if owner is None and _dirty(authored):
            raise WorktreePolicyError(
                f"unowned linked worktree {authored} is dirty; refusing adoption"
            )
        _assert_owner(config, plan, allow_missing=owner is None)
        if owner is not None:
            _assert_same_worktree(plan, owner, made="")
        if provision:
            plan = _with_identity(plan)
            _write_owner(Path(plan.owner_file), _owner_record(config, plan))
        _apply_runtime_workdir(config, plan)
        return plan

    _dispatch(
        cli,
        ["assert-context", "--repo", str(authored), "--intent", "read"],
        timeout_s=timeout_s,
        authority_branch=authority_branch,
    )
    changed = _dirty(authored)
    if changed:
        preview = "; ".join(changed[:12])
        raise WorktreePolicyError(
            f"authority checkout {authored} is dirty; preserve/migrate these changes "
            f"before SAC can create an agent worktree: {preview}"
        )
    plan = _planned_from_authority(config, info)
    target = Path(plan.resolved_workdir)
    if not target.exists():
        adopted = _adoptable_agent_worktree(
            config, Path(plan.repo_root), _read_owner(Path(plan.owner_file))
        )
        if adopted is not None:
            plan = adopted
            target = Path(plan.resolved_workdir)
    owner_path = Path(plan.owner_file)
    owner = _read_owner(owner_path)
    branch_exists = _branch_exists(plan)
    if not target.exists() and branch_exists != (owner is not None):
        detail = (
            "branch exists without ownership"
            if branch_exists
            else "ownership exists without branch"
        )
        raise WorktreePolicyError(
            f"worktree ownership conflict for {target}: {detail}; refusing recovery"
        )
    if target.exists():
        if plan.action == "reuse-adopted":
            _assert_owner(config, plan, allow_missing=True)
        else:
            _assert_owner(config, plan, allow_missing=False)
        plan = _as_checked_out(
            cli,
            plan,
            owner,
            info,
            log=provision,
            timeout_s=timeout_s,
            authority_branch=authority_branch,
        )
        if provision:
            plan = _with_identity(plan)
            _write_owner(owner_path, _owner_record(config, plan))
    else:
        _authorize_create(
            cli,
            plan,
            branch_exists=branch_exists,
            timeout_s=timeout_s,
            authority_branch=authority_branch,
        )
    if not target.exists() and provision:
        if owner is not None:
            _assert_owner(config, plan, allow_missing=False)
        command = _worktree_add_argv(plan, branch_exists=branch_exists)[3:]
        _add_worktree(Path(plan.repo_root), *command)
        plan = _with_identity(plan)
        _write_owner(owner_path, _owner_record(config, plan))
    _apply_runtime_workdir(config, plan)
    return plan


def enforce_task_worktree_policy(
    config: Any,
    *,
    provision: bool = True,
    cli_path: Path | str | None = None,
    timeout_s: float = 10.0,
) -> WorktreePolicyProof | None:
    """Provision/reuse and approve a write-capable agent task.

    ``cli_path=None`` (default) decides in-process; pass an executable path
    to keep using an external policy CLI.
    """
    if str(getattr(config, "kind", "Agent")) == "AgentProxy":
        return None
    cli = Path(cli_path).expanduser() if cli_path is not None else None
    authority_branch = _config_authority_branch(config)
    projection = _dispatch(
        cli,
        ["check-projections"],
        timeout_s=timeout_s,
        authority_branch=authority_branch,
    )
    if projection.get("decision") != "current":
        raise WorktreePolicyError("worktree policy projections were not current")
    policy_sha = _sha256(projection, "policy_sha256")
    projection_sha = _sha256(projection, "projection_sha256")
    plan = plan_task_worktree(
        config, provision=provision, cli_path=cli, timeout_s=timeout_s
    )
    assert plan is not None
    target = Path(plan.resolved_workdir)
    if target.exists():
        context = _dispatch(
            cli,
            ["assert-context", "--repo", str(target), "--intent", "edit"],
            timeout_s=timeout_s,
            authority_branch=authority_branch,
        )
    else:
        context = {
            **_dispatch(
                cli,
                ["inspect", "--repo", plan.repo_root],
                timeout_s=timeout_s,
                authority_branch=authority_branch,
            ),
            "repo_root": plan.resolved_workdir,
            "branch": plan.branch,
            "surface": "planned-linked-worktree",
        }
    context_policy = _sha256(context, "policy_sha256")
    context_projection = _sha256(context, "projection_sha256")
    if (context_policy, context_projection) != (policy_sha, projection_sha):
        raise WorktreePolicyError(
            "worktree policy identity changed between projection and context checks"
        )
    schema_version = context.get("schema_version")
    if not isinstance(schema_version, int) or isinstance(schema_version, bool):
        raise WorktreePolicyError("worktree policy result has no valid schema_version")
    proof = WorktreePolicyProof(
        policy_id=_text(context, "policy_id"),
        schema_version=schema_version,
        policy_sha256=context_policy,
        projection_sha256=context_projection,
        repo_root=_text(context, "repo_root"),
        branch=_text(context, "branch"),
        surface=_text(context, "surface"),
        authored_workdir=plan.authored_workdir,
        resolved_workdir=plan.resolved_workdir,
        worktree_action=plan.action,
    )
    setattr(config, "_worktree_policy_proof", proof)
    return proof


def check_task_worktree_policy(config: Any) -> None:
    """Refuse an inadmissible workspace early, leaving ``config`` untouched.

    Planning points ``config.workdir`` at the planned worktree. Before that
    worktree exists, a later provisioning call on the same config would inspect
    a missing directory and refuse every first start, so check a copy.
    """
    enforce_task_worktree_policy(copy.copy(config), provision=False)


def refresh_task_worktree_owner(config: Any) -> None:
    """Persist launch identity after SAC allocates the incarnation UUID."""
    plan = getattr(config, "_worktree_plan", None)
    if not isinstance(plan, WorktreePlan):
        return
    if not Path(plan.resolved_workdir).is_dir():
        raise WorktreePolicyError(
            f"resolved worktree disappeared before launch: {plan.resolved_workdir}"
        )
    _assert_owner(config, plan, allow_missing=False)
    _write_owner(Path(plan.owner_file), _owner_record(config, plan))


def worktree_policy_artifact(config: Any) -> dict[str, str | int] | None:
    proof = getattr(config, "_worktree_policy_proof", None)
    return proof.as_artifact() if isinstance(proof, WorktreePolicyProof) else None
