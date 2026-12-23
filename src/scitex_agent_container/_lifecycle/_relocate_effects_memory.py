"""Carry the ``memory/`` that Claude Code keeps beside the MAIN checkout.

For an agent in a linked worktree the conversation and the memory are in two
project folders: the conversation under the worktree, ``memory/`` under the main
checkout. The transport carries the first folder; this carries the second.
"""

from __future__ import annotations

from ._relocate_execute import StepResult
from ._relocate_move_aside import move_aside_destination
from ._relocate_transcript_home import transcript_home_from_spec
from ._relocate_transport import MEMORY_DIRNAME
from ._relocate_transport_paths import derive_target_dir
from ._relocate_transport_ssh import list_transcript_dir, move_dir_aside

__all__ = ["MemoryEffects"]


class MemoryEffects:
    """Mixin: part of the transport phase. Expects ``RelocateAdapters``' attributes."""

    def _carry_repo_memory(self, source_dir: str) -> StepResult | None:
        """``None`` when the memory arrived, or when there is none to carry."""
        if not (self.source_repo_root and self.target_repo_root):
            return None
        home = transcript_home_from_spec(self.spec).path
        source_repo_dir, target_repo_dir = (
            derive_target_dir(target_home=home, target_resolved_workdir=root).path
            for root in (self.source_repo_root, self.target_repo_root)
        )
        if source_repo_dir == source_dir:
            return None
        listing = list_transcript_dir(
            self.source, source_repo_dir, exec_fn=self.exec_fn
        )
        if listing is None:
            return StepResult(
                ok=None,
                detail=f"{source_repo_dir} on {self.from_host} was not listed, so "
                "whether the agent has a memory there is unknown",
                hint="list that folder on the source, then re-run the transport",
            )
        if MEMORY_DIRNAME not in listing:
            return None
        memory = f"{target_repo_dir}/{MEMORY_DIRNAME}"
        aside = move_aside_destination(memory, self.stamp)
        moved = move_dir_aside(self.target, memory, aside, exec_fn=self.exec_fn)
        if moved is not True:
            return StepResult(
                ok=None if moved is None else False,
                detail=f"{memory} on {self.to_host} could not be moved aside to {aside}",
                hint="move it aside by hand and re-run; nothing is overwritten",
            )
        refused = self._carry_directories(
            source_repo_dir, target_repo_dir, (MEMORY_DIRNAME,)
        )
        if refused is None:
            self.repo_memory_dir = memory
        return refused
