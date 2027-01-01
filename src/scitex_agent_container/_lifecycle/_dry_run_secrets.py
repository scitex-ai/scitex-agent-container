"""Leave no secret on disk after ``sac agents start --dry-run``.

A dry run prepares the agent's home the way a start does, and a start writes
secret VALUES there: the GitHub and Telegram tokens into ``.env``, the API key
into ``secret-env/apptainer.env``, the Hermes key and logins into its profile.
A start needs them. A dry run only shows the command, yet it left them behind,
also for agents that were never started.

So the files that hold secrets are remembered before the dry run and put back
afterwards, also when it stops halfway: a file that was not there is removed,
and one that was, perhaps in use by the running agent, keeps its content.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

__all__ = ["secrets_put_back", "secret_files"]


def secret_files(config) -> list[Path]:
    """Every file into which preparing ``config`` writes a secret value."""
    from .._listen.agent_tokens import pending_token_path
    from ..runtimes._apptainer_secret_env import secret_env_file_path
    from ..runtimes._hermes_profile import API_KEY_FILE
    from ..runtimes._opencode_profile import (
        PROFILE_DIRNAME,
        PROFILE_ENV_FILENAME,
        PROFILE_FILENAME,
    )
    from ..runtimes._pg_identity_credentials import DEFAULT_CONTAINER_PGPASSFILE
    from ..runtimes._pg_identity_credentials import _marker as ownership_marker
    from ..runtimes._to_home_overlay import resolve_overlay_upper_home
    from ..runtimes._tui_session_support import state_dir_for_config

    state_dir = state_dir_for_config(config)
    homes = [state_dir / "home"]
    overlay_home = resolve_overlay_upper_home(config)
    if overlay_home is not None:
        homes.append(overlay_home)
    files = [
        secret_env_file_path(state_dir),
        pending_token_path(state_dir),
        state_dir / API_KEY_FILE,
    ]
    pgpass = Path(DEFAULT_CONTAINER_PGPASSFILE).relative_to("/home/agent")
    for home in homes:
        # Writing the new login file retires the old one, so both count.
        for login in (home / pgpass, home / ".sac-pgpass"):
            files += [login, ownership_marker(login)]
        files += [
            home / ".env",
            # An MCP entry carries its values with it, here and below.
            home / ".mcp.json",
            home / ".hermes" / "config.yaml",
            home / PROFILE_DIRNAME / PROFILE_FILENAME,
            home / ".hermes" / ".env",
            home / ".hermes" / "auth.json",
            home / PROFILE_DIRNAME / PROFILE_ENV_FILENAME,
        ]
    return files


def _read(path: Path) -> tuple[bytes, int] | None:
    """Content and mode, or ``None`` when there is no such file."""
    try:
        return path.read_bytes(), path.stat().st_mode & 0o777
    except (FileNotFoundError, NotADirectoryError):
        return None


def _put_back(path: Path, before: tuple[bytes, int] | None) -> None:
    if before is None:
        path.unlink(missing_ok=True)
        return
    content, mode = before
    if _read(path) == before:
        return
    # Replaced in one step: a running agent never reads half a file.
    temporary = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    fd = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.write(fd, content)
    finally:
        os.close(fd)
    os.chmod(temporary, mode)
    os.replace(temporary, path)


@contextmanager
def secrets_put_back(config) -> Iterator[None]:
    """Undo, on the way out, what the block did to the files with secrets."""
    # A link points at a login shared with others; a dry run never follows it.
    before = {p: _read(p) for p in secret_files(config) if not p.is_symlink()}
    try:
        yield
    finally:
        for path, content in before.items():
            _put_back(path, content)
