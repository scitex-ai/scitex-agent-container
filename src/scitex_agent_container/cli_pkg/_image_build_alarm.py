"""Tell a person when an image build that nobody watches fails.

No path of its own: the failure is written to sac's event log like the
verdicts of the other scheduled jobs, and one message goes out, through the
alarm command (as in ``sac agents check-screens``) or else to the lead (as in
``sac accounts refresh``).
"""

from __future__ import annotations

import signal
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path

from .._account.refresh_alarm import _notify_lead_blocker
from .._events import SubjectState, SubjectVerdict, emit_subject_verdicts
from .._ratelimit._tell import run_alarm
from ._helpers._console import logger

SUBSYSTEM = "image-build"


class BuildStopped(RuntimeError):
    """The build got the signal to end, for example at the end of its time."""


def _stop(signum: int, _frame: object) -> None:
    raise BuildStopped(f"stopped by signal {signum} before the end")


def _record(image: str, state: SubjectState, detail: str, log: Path | None) -> None:
    verdict = "build_failed" if state is SubjectState.DEGRADED else "built"
    emit_subject_verdicts(
        SUBSYSTEM,
        [SubjectVerdict(image, state, verdict, detail, subject_kind="image")],
        path=log,
    )


@contextmanager
def tell_failure(
    image: str,
    command: str | None,
    *,
    log: Path | None = None,
    run: Callable[[str, str], None] = run_alarm,
    tell_lead: Callable[[str, str], None] = _notify_lead_blocker,
) -> Iterator[None]:
    """Send one message when the body fails, then let the error go on."""
    before = signal.signal(signal.SIGTERM, _stop)
    try:
        yield
    except Exception as exc:
        text = f"The build of the image {image} failed: {exc}"
        _record(image, SubjectState.DEGRADED, text, log)
        try:
            if command:
                run(command, f"{text}\n")
            else:
                tell_lead(text, "The current image stays as it is.")
        except Exception as not_told:  # stx-allow: fallback (reason: the build error must reach the caller, and it is in the event log)
            logger.error("nobody was told about the failure: %s", not_told)
        raise
    else:
        _record(image, SubjectState.HEALTHY, "built", log)
    finally:
        signal.signal(signal.SIGTERM, before)


__all__ = ["SUBSYSTEM", "BuildStopped", "tell_failure"]
