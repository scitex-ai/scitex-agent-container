"""Restore an absent owned checkout without changing its retained identity.

When the folder is there but a start refuses it, because nothing proves that it is
the agent's own, the same two steps (look, then apply that receipt) approve it.

Neutral policy approves the exact shape. SAC compares review receipts, invokes
normal Git worktree add, and verifies preserved primary/owner/branch state.
It neither launches an agent nor adopts, rewrites, or deletes ownership.
"""

from __future__ import annotations

import contextlib
import fcntl
import hashlib
import json
import os
import stat
from pathlib import Path
from typing import Any, Iterator

from ._worktree_contents import ContentsError, read_contents
from ._worktree_identity import CHECKOUT_FILE, new_id, points_back
from ._worktree_policy import (
    WorktreePolicyError,
    _add_worktree,
    _admin_dir,
    _bind,
    _dispatch,
    _git,
    _owner_path,
    _read_owner,
    _recorded_id,
    _sha256,
    _text,
    _tokens,
    _write_owner,
)
from ._worktree_policy_engine import _look, _open_changes


def _digest(value: dict[str, Any]) -> str:
    raw = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(raw).hexdigest()


def _approval(config, expected_tip, cli, timeout_s):
    projection = _dispatch(cli, ["check-projections"], timeout_s=timeout_s)
    owner = _owner_path(config).absolute()
    record = _read_owner(owner)
    if record is None:
        raise WorktreePolicyError(
            "owned restore requires the original ownership record"
        )
    repo = Path(_text(record, "repo_root"))
    authored = str(Path(config.workdir).expanduser().absolute())
    if authored not in {str(repo), _text(record, "worktree")}:
        raise WorktreePolicyError(
            "configured workdir differs from the recorded repository and owned checkout"
        )
    result = _dispatch(
        cli,
        [
            "check-owned-restore",
            "--repo",
            str(repo),
            "--agent",
            str(config.name),
            "--owner-file",
            str(owner),
            "--expected-tip",
            expected_tip,
        ],
        timeout_s=timeout_s,
    )
    for key in ("policy_sha256", "projection_sha256"):
        if _sha256(result, key) != _sha256(projection, key):
            raise WorktreePolicyError(
                "restore policy/projection changed during approval"
            )
    for key in ("owner_sha256", "primary_status_sha256", "worktree_registry_sha256"):
        _sha256(result, key)
    for key in ("worktree", "restore_branch", "primary_head", "git_common_dir"):
        _text(result, key)
    command = [
        "git",
        "-C",
        str(repo),
        "worktree",
        "add",
        result["worktree"],
        result["restore_branch"],
    ]
    if (
        result.get("operation") != "restore-owned-worktree"
        or result.get("agent") != str(config.name)
        or result.get("repo_root") != str(repo)
        or result.get("owner_file") != str(owner)
        or result.get("expected_tip") != expected_tip
        or result.get("command") != command
    ):
        raise WorktreePolicyError(
            "restore approval does not describe the exact requested operation"
        )
    status_argv = result.get("primary_status_argv")
    if (
        not isinstance(status_argv, list)
        or not status_argv
        or status_argv[0] != "status"
        or any(not isinstance(arg, str) for arg in status_argv)
    ):
        raise WorktreePolicyError(
            "restore approval has no primary status inspection argv"
        )
    return result


def _verify(receipt, cli, timeout_s):
    repo = Path(receipt["repo_root"])
    target = Path(receipt["worktree"])
    info = _dispatch(cli, ["inspect", "--repo", str(target)], timeout_s=timeout_s)
    then = (
        "look at the folder and approve it with `sac agents restore-worktree "
        f"{receipt['agent']} --expected-tip {receipt['expected_tip']}`"
    )
    try:
        primary = _open_changes(repo, *receipt["primary_status_argv"][1:], then=then)
        stored = _open_changes(
            repo, "--untracked-files=no", "--", ".worktrees", then=then
        )
        changed = _open_changes(target, then=then)
    except WorktreePolicyError as exc:
        raise WorktreePolicyError(
            f"{target} is there again and nothing was deleted, but the restore is "
            f"not verified: {exc}"
        ) from exc
    status = "\n".join(primary).strip()
    unchanged = (
        hashlib.sha256(Path(receipt["owner_file"]).read_bytes()).hexdigest()
        == receipt["owner_sha256"]
        and _git(repo, "rev-parse", "HEAD").stdout.strip() == receipt["primary_head"]
        and _git(repo, "branch", "--show-current").stdout.strip() == receipt["branch"]
        and hashlib.sha256(status.encode()).hexdigest()
        == receipt["primary_status_sha256"]
        and not stored
        and info.get("surface") == "linked-worktree"
        and info.get("git_common_dir") == receipt["git_common_dir"]
        and info.get("branch") == receipt["restore_branch"]
        and info.get("policy_sha256") == receipt["policy_sha256"]
        and info.get("projection_sha256") == receipt["projection_sha256"]
        and _git(target, "rev-parse", "HEAD").stdout.strip() == receipt["expected_tip"]
        and _git(
            repo, "rev-parse", "refs/heads/" + receipt["restore_branch"]
        ).stdout.strip()
        == receipt["expected_tip"]
        and not changed
    )
    if not unchanged:
        raise WorktreePolicyError(
            "restore postverification failed; preserve the checkout for inspection, do not force or delete it"
        )


@contextlib.contextmanager
def _restore_lock(owner_file: Path) -> Iterator[None]:
    """One official restore or approval of this agent at a time."""
    lock_path = owner_file.with_name("worktree-restore.lock")
    try:
        descriptor = os.open(lock_path, os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    except OSError as exc:
        raise WorktreePolicyError(f"cannot acquire owned restore lock: {exc}") from exc
    if not stat.S_ISREG(os.fstat(descriptor).st_mode):
        os.close(descriptor)
        raise WorktreePolicyError("owned restore lock must be a regular file")
    with os.fdopen(descriptor, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise WorktreePolicyError(
                "another official owned restore is in progress"
            ) from exc
        yield


def _review(config, expected_tip) -> tuple[dict[str, Any], dict[str, Any]]:
    """The receipt of the folder that is there, and what it does not cover."""
    record = _read_owner(_owner_path(config))
    if record is None:
        raise WorktreePolicyError(
            "owned restore requires the original ownership record"
        )
    receipt, ignored = _present_worktree(config, record, expected_tip)
    looked = _look(Path(receipt["worktree"]))
    return receipt, {
        "cannot_tell": looked.way_out() if looked.unknown else None,
        "ignored_files": ignored,
        "note": f"{ignored} ignored files are not covered by this receipt; list them "
        f"with `git -C {receipt['worktree']} status --ignored`",
    }


def _approve_present(config, expected_tip, receipt_sha256) -> dict[str, Any]:
    """Mark the folder that is there, if it is still exactly the reviewed one."""
    with _restore_lock(_owner_path(config).absolute()):
        receipt, not_covered = _review(config, expected_tip)
        digest = _digest(receipt)
        if digest != receipt_sha256:
            shown = json.dumps(
                {"receipt": receipt, "receipt_sha256": digest, **not_covered},
                indent=2,
                sort_keys=True,
            )
            raise WorktreePolicyError(
                f"{receipt['worktree']} changed since review; nothing was approved. "
                f"Look at it again. The receipt is now:\n{shown}"
            )
        owner_file = Path(receipt["owner_file"])
        token = new_id()
        _bind(Path(receipt["git_dir"]), Path(receipt["worktree"]), token)
        named = {key: receipt[key] for key in ("branch", "git_dir")}
        record = {**(_read_owner(owner_file) or {}), **named, "worktree_id": token}
        _write_owner(owner_file, record)
    return {
        "mode": "apply",
        "receipt": receipt,
        "receipt_sha256": digest,
        "verified": True,
        "not_covered": not_covered,
    }


def _present_worktree(config, record, expected_tip) -> tuple[dict[str, Any], int]:
    """What a person approves when they say: this folder is the agent's own.

    Everything in the receipt is under its SHA256: which folder it is (device and
    inode too), what git and sac know of it, and the content of all files.
    """
    repo = Path(_text(record, "repo_root"))
    target = Path(_text(record, "worktree"))
    if record.get("agent") != str(config.name):
        raise WorktreePolicyError(
            f"the ownership record belongs to {record.get('agent')!r}, "
            f"not to {str(config.name)!r}"
        )
    if str(Path(config.workdir).expanduser().absolute()) not in {
        str(repo),
        str(target),
    }:
        raise WorktreePolicyError(
            "configured workdir differs from the recorded repository and owned checkout"
        )
    admin = _admin_dir(target)
    common = (admin / _git(target, "rev-parse", "--git-common-dir").stdout.strip()).resolve()
    expected = (repo / _git(repo, "rev-parse", "--git-common-dir").stdout.strip()).resolve()
    if common != expected or admin == common or not points_back(admin, target):
        raise WorktreePolicyError(
            f"{target} is not a linked worktree of {repo} that git knows under this path"
        )
    # Refuses a file that is no token or is tracked.
    in_git, in_checkout = _tokens(target, admin)
    head = _git(target, "rev-parse", "HEAD").stdout.strip()
    if head != expected_tip:
        raise WorktreePolicyError(
            f"{target} is at {head}, not at the expected commit {expected_tip}"
        )
    owner_file = _owner_path(config).absolute()
    try:
        contents = read_contents(target, skip=(CHECKOUT_FILE,))
    except ContentsError as exc:
        raise WorktreePolicyError(f"{exc}; nothing was approved") from exc
    place = target.lstat()
    receipt = {
        "operation": "approve-present-worktree",
        "agent": str(config.name),
        "repo_root": str(repo),
        "worktree": str(target),
        "real_path": str(target.resolve()),
        "device": place.st_dev,
        "inode": place.st_ino,
        "git_dir": str(admin),
        "token_in_git": in_git or None,
        "token_in_checkout": in_checkout or None,
        "branch": _git(target, "rev-parse", "--abbrev-ref", "HEAD").stdout.strip(),
        "recorded_branch": record.get("branch"),
        "expected_tip": head,
        "changes": list(contents.changes),
        "contents_sha256": contents.sha256,
        "files_read": contents.files,
        "bytes_read": contents.size,
        "owner_file": str(owner_file),
        "owner_sha256": hashlib.sha256(owner_file.read_bytes()).hexdigest(),
        "reason": "the folder stays as it is; only the token and the record are written",
    }
    return receipt, contents.ignored


def restore_owned_task_worktree(
    config: Any,
    *,
    expected_tip: str,
    apply: bool = False,
    receipt_sha256: str | None = None,
    cli_path: str | Path | None = None,
    timeout_s: float = 10,
) -> dict[str, Any]:
    """Dry-run one missing owned checkout; apply only the exact reviewed receipt.

    Apply serializes official restores and repeats full neutral approval just
    before Git. Git's ordinary no-force add handles path/branch contention.
    A failed postverification leaves evidence intact for explicit review.

    ``cli_path=None`` (default) decides in-process; pass an executable path
    to keep using an external policy CLI.
    """
    cli = Path(cli_path).expanduser() if cli_path else None
    if apply and not receipt_sha256:
        raise WorktreePolicyError("apply requires the exact dry-run receipt SHA256")
    owner = _read_owner(_owner_path(config))
    present = owner is not None and (Path(_text(owner, "worktree")) / ".git").is_file()
    if present and apply:
        return _approve_present(config, expected_tip, receipt_sha256)
    not_covered = None
    if present:
        approval, not_covered = _review(config, expected_tip)
    else:
        approval = _approval(config, expected_tip, cli, timeout_s)
    digest = _digest(approval)
    if apply and digest != receipt_sha256:
        raise WorktreePolicyError(
            "restore receipt changed since review; run dry-run again"
        )
    result = {
        "mode": "apply" if apply else "dry-run",
        "receipt": approval,
        "receipt_sha256": digest,
        "verified": False,
    }
    if not_covered is not None:
        result["not_covered"] = not_covered
    if not apply:
        return result
    with _restore_lock(Path(approval["owner_file"])):
        current = _approval(config, expected_tip, cli, timeout_s)
        if current != approval:
            raise WorktreePolicyError(
                "restore state raced after approval; no worktree was added"
            )
        _add_worktree(
            Path(approval["repo_root"]),
            approval["worktree"],
            approval["restore_branch"],
        )
        _verify(approval, cli, timeout_s)
        # The approved restore is the same worktree for the next start.
        recorded = _recorded_id(_read_owner(Path(approval["owner_file"])))
        if recorded:
            target = Path(approval["worktree"])
            _bind(_admin_dir(target), target, recorded)
    result["verified"] = True
    return result


__all__ = ["restore_owned_task_worktree"]
