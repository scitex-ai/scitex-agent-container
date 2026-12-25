"""One look at every session: close, answer or report what makes it stand still.

What sac does by itself is small on purpose:

* The usage-limit menu is closed with Esc, which chooses nothing, and only when
  the account has quota again. No other key is ever sent to it: one of its
  choices costs money.
* A permission is never granted. A question that stands unchanged for
  :data:`STAND_S` gets the answer "No", so that the agent can look for another way.
  A person hears of it only when that did not help, or when it happens often.
* The question how to resume gets "Resume full session as-is", with the keys of
  :mod:`..runtimes.prompts`.

Directly before every key the screen is read again.
"""

from __future__ import annotations

import subprocess
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any, Callable, Sequence

import scitex_logging as slogging

from .._ratelimit._tell import run_alarm
from ..runtimes._pane_acceptance import is_busy
from ..runtimes.prompts import respond_modal
from ._idle import Idle, IdleRound
from ._japanese import in_japanese
from ._life import IDLE_SUFFIX, Life, Signs
from ._memory import Record, load, memory_path, only_one, save
from ._quota import Login, Quota, login_of_session, started_by_sac
from ._read import LIMIT, OTHER, PERMISSION, RESUME, STOPPED, Question, read_screen
from ._tmux import Screens, ScreenUnreadable

logger = slogging.getLogger(__name__)

STAND_S = 600.0
REPEAT_S = 3600.0
SETTLE_S = 12.0
_BETWEEN_LOOKS_S = 3.0
#: So many permission questions within :data:`REPEAT_S` are told as well.
OFTEN = 3
#: A limit menu that is back this soon is the same standstill, not a new one.
_BACK_AGAIN_S = 1800.0
_FORGET_S = 7 * 86400.0
SILENT = "silent"

_STANDS = {
    LIMIT: "stands at the usage-limit menu",
    PERMISSION: "asks for a permission, nothing was granted",
    RESUME: "stands at the question how to resume its conversation",
    OTHER: "stands at a question that sac does not answer",
    STOPPED: "stopped at its usage limit, no menu is open",
    SILENT: "no sign of life",
}


@dataclass
class Session:
    """One session in this look."""

    name: str
    question: Question | None = None
    unreadable: str = ""
    scrolled: bool = False
    works: bool = False
    minutes: int = 0
    #: Why it stands, and what was or would be done.
    details: list[str] = field(default_factory=list)
    pressed: bool = False
    pid: int | None = None
    #: The pane that was read, see :attr:`._tmux.Screen.place`.
    pane: str = ""
    #: Minutes since each trace of life; ``None`` when not known or not asked.
    signs: dict[str, int | None] | None = None

    @property
    def detail(self) -> str:
        return "; ".join(self.details)

    def to_dict(self) -> dict[str, object]:
        state = self.question.kind if self.question else "no-question"
        return {
            "session": self.name,
            "state": "unreadable" if self.unreadable else state,
            "minutes": self.minutes,
            "detail": self.unreadable or self.detail,
            "last_sign_minutes": self.signs,
        }


@dataclass
class Outcome:
    sessions: list[Session] = field(default_factory=list)
    #: The lines of the alarm, sent or not.
    alarm: list[str] = field(default_factory=list)
    alarm_failed: bool = False
    #: Another run was busy with the same server, so this one did nothing.
    skipped: bool = False

    def exit_code(self) -> int:
        if self.alarm_failed:
            return 1
        return 2 if any(s.unreadable for s in self.sessions) else 0


@dataclass
class _Look:
    screens: Screens
    quota: Quota
    #: Of the sessions that sac does not run.
    login: Login
    is_agent: Callable[[str], bool]
    login_of: Callable[[str], Login | None]
    apply: bool
    now: float
    sleep: Callable[[float], None]
    records: dict[str, Record]

    def see(self, session: Session) -> None:
        try:
            screen = self.screens.read(session.name)
        except ScreenUnreadable as exc:
            session.unreadable = str(exc)
            logger.warning("%s could not be read: %s", session.name, exc)
            return
        session.question = read_screen(screen.text)
        session.scrolled, session.pid = screen.scrolled, screen.pid
        session.pane = screen.place
        session.works = session.question is None and is_busy(screen.text)

    def remember(self, session: Session) -> None:
        """Since when the active pane of the session stands at this question."""
        record = self.records.setdefault(session.name, Record())
        question = session.question
        if question is None:
            if record.kind:
                record.was, record.over_at = record.kind, self.now
            record.kind = record.mark = ""
            session.minutes = 0
            return
        stands = (question.kind, question.mark, session.pane)
        if (record.kind, record.mark, record.pane) != stands:
            back_again = (
                not record.kind
                and record.pane == session.pane
                and record.was == question.kind == LIMIT
                and self.now - record.over_at < _BACK_AGAIN_S
            )
            if not back_again:
                record.since = self.now
            record.kind, record.mark, record.pane = stands
            if question.kind == PERMISSION:
                hour = [at for at in record.asked_at if self.now - at < REPEAT_S]
                record.asked_at = [*hour, self.now]
        session.minutes = int(self.age(record) // 60)

    def age(self, record: Record) -> float:
        return max(0.0, self.now - record.since)

    def act(self, session: Session) -> None:
        """Do what may be done about the question, or say what would be done."""
        question, record = session.question, self.records[session.name]
        if question is None:
            return
        if question.kind in (LIMIT, STOPPED):
            login = self.login_of(session.name) or self.login
            if not self.apply:
                # Asking costs a little of the quota, so a mere look does not.
                account = (
                    f"account {login.account}" if login.account else "account not known"
                )
                session.details.append(f"{account}: quota not asked")
            else:
                session.details.append(self.quota.describe(login))
            if question.kind == STOPPED or (self.apply and not self.quota.left(login)):
                return
            would = "close the menu with Esc if it has quota"
        elif question.kind == PERMISSION and self.age(record) >= STAND_S:
            # Also when the key cannot be sent: then a person must know as well.
            record.no_at = record.no_at or self.now
            would = "answer No"
        elif question.kind == RESUME:
            # The start of an agent answers this itself within seconds.
            if self.is_agent(session.name) and not self.age(record):
                return
            would = "choose the full session"
        else:
            return
        if session.scrolled:
            session.details.append("no key was sent, somebody scrolls there")
        elif not self.apply:
            session.details.append(f"would {would}")
        else:
            try:
                self._answer(session, question)
            except ScreenUnreadable as exc:
                logger.warning("no key was sent to %s: %s", session.name, exc)

    def _answer(self, session: Session, question: Question) -> None:
        if question.kind == LIMIT:
            self._press(session, question, "Escape")
        elif question.kind == PERMISSION:
            self._press(session, question, question.no_key)
        else:

            def press(key: str) -> None:
                if session.pressed:
                    self.sleep(0.5)
                self._press(session, question, key)

            respond_modal("resume-session", press)

    def _press(self, session: Session, question: Question, key: str) -> None:
        """Press ``key`` only if exactly this question is still open in this pane."""
        screen = self.screens.read(session.name)
        if screen.scrolled or screen.place != session.pane:
            return
        if read_screen(screen.text) != question:
            return
        self.screens.press(screen, key)
        session.pressed = True

    def look_again(self, pressed: list[Session]) -> None:
        """Do the sessions that got a key go on with their work?"""
        self.sleep(SETTLE_S)
        before = {session.name: self._text(session) for session in pressed}
        self.sleep(_BETWEEN_LOOKS_S)
        for session in pressed:
            asked, pane = session.question, session.pane
            assert asked is not None
            self.see(session)
            if session.unreadable:
                continue
            if (session.question, session.pane) == (asked, pane):
                session.details.append("the key that sac sent did not help")
                continue
            if session.question is None and not session.works:
                session.works = before[session.name] != self._text(session)
            self.remember(session)
            goes_on = "it works" if session.works else "it does not work yet"
            done = f"sac answered the {asked.kind}, {goes_on}"
            session.details = [] if session.question else [done]
            if asked.kind == LIMIT and not session.works:
                note = "sac closed the usage-limit menu, but it does not work yet"
                self.records[session.name].note = note

    def _text(self, session: Session) -> str:
        try:
            return self.screens.read(session.name).text
        except ScreenUnreadable:
            return ""


def _line(
    session: Session, record: Record, urgent: bool, now: float
) -> tuple[str, Callable[[], None]] | None:
    """What a person must hear about this session now, and how to note it down."""
    parts: list[str] = []
    done: dict[str, Any] = {}
    if record.note and now - record.note_told_at >= REPEAT_S:
        parts.append(record.note)
        done |= {"note": "", "note_told_at": now}
    if session.question:
        kind = session.question.kind
        stands, often = now - record.since >= STAND_S, 0
        if kind == PERMISSION:
            # sac answers it alone; a person is needed when that did not help.
            stands = bool(record.no_at) and now - record.no_at >= STAND_S
            often = len(record.asked_at) if len(record.asked_at) >= OFTEN else 0
        if (urgent or stands or often) and now - record.told_at >= REPEAT_S:
            text = f"{_STANDS[kind]} ({session.minutes} min)"
            if kind == SILENT:
                text = f"{_STANDS[kind]} for {session.minutes} min"
            if often:
                text = (
                    f"asked for a permission {often} times within an hour, "
                    "nothing was granted"
                )
            parts.append(f"{text}, {session.detail}" if session.details else text)
            # Often is not a standstill, so there is no end to tell.
            done |= {"told_at": now} | ({"open": kind} if urgent or stands else {})
    elif record.open:
        if record.open == SILENT:
            parts.append("shows signs of life again")
        elif session.works:
            parts.append("works again")
        else:
            parts.append("the question is gone, it is not busy now")
        done["open"] = ""
    if not parts:
        return None

    def note_down() -> None:
        for key, value in done.items():
            setattr(record, key, value)

    return f"{session.name}: {'; '.join(parts)}", note_down


def check_screens(
    patterns: Sequence[str],
    *,
    screens: Screens | None = None,
    login: Login = Login(),
    apply: bool = False,
    alarm_command: str = "",
    alarm_language: str = "en",
    silent_after: float | None = None,
    life: Life | None = None,
    left_out: Sequence[str] = (),
    idle: Idle | None = None,
    quota: Quota | None = None,
    is_agent: Callable[[str], bool] = started_by_sac,
    login_of: Callable[[str], Login | None] = login_of_session,
    memory: Path | None = None,
    now: float | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> Outcome:
    """Look at every session whose name matches one of ``patterns``.

    ``login`` is that of the sessions which sac does not run. After
    ``silent_after`` minutes without a trace in ``life`` a session is named too;
    not those in ``left_out`` and those that end in ``-plain``. ``idle`` tells agents
    that finished to go on, see :mod:`._idle`. The alarm is English, or Japanese with
    ``alarm_language="ja"``.

    Without ``apply`` nothing is pressed, sent or written down, and no account is
    asked for its quota. Raises
    :class:`ScreenUnreadable` when tmux does not even list its sessions.
    """
    screens = screens or Screens()
    memory = memory or memory_path(screens.socket_name)

    def run() -> Outcome:
        look = _Look(
            screens=screens,
            quota=quota or Quota(),
            login=login,
            is_agent=is_agent,
            login_of=login_of,
            apply=apply,
            now=time.time() if now is None else now,
            sleep=sleep,
            records=load(memory),
        )
        silence = _Silence(silent_after, life or Life(), left_out)
        try:
            told = _look_at_all(look, patterns, silence, idle)
        except ScreenUnreadable as exc:
            if apply:
                save(memory, look.records, _last_run(look.now, 2, error=str(exc)))
            raise
        if alarm_language == "ja":
            told.outcome.alarm = [in_japanese(line) for line in told.outcome.alarm]
        if apply:
            told.tell(look, memory, alarm_command)
        return told.outcome

    if not apply:
        return run()
    with only_one(memory) as alone:
        return run() if alone else Outcome(skipped=True)


def _last_run(now: float, exit_code: int | None, **more: object) -> dict:
    """What another watcher reads. ``exit_code`` is None while the run goes on."""
    time_text = datetime.fromtimestamp(now, timezone.utc).isoformat(timespec="seconds")
    return {"at": now, "time": time_text, "exit_code": exit_code, **more}


@dataclass
class _Silence:
    """Which sessions left no trace for too long. Reports only."""

    after: float | None
    life: Life
    left_out: Sequence[str]

    def judge(self, session: Session, record: Record, now: float) -> bool:
        """Note the traces of ``session``; True when it is silent."""
        if self.after is None:
            return False
        signs: Signs = self.life.signs(session.name, session.pid)
        session.signs = signs.minutes(now)
        if session.question:
            return False
        ages = [
            f"{name.replace('_', ' ')} {'unknown' if age is None else f'{age} min ago'}"
            for name, age in session.signs.items()
            if age is not None or name == "transcript"
        ]
        session.details.append(", ".join(ages))
        if session.name.endswith(IDLE_SUFFIX) or session.name in self.left_out:
            session.details.append("may be idle")
            return False
        if signs.newest is None:
            return False
        # A session that has just come back from a menu gets time to go on.
        minutes = (now - max(signs.newest, record.over_at)) / 60
        if minutes <= self.after:
            return False
        session.question, session.minutes = Question(SILENT), int(minutes)
        return True


@dataclass
class _Findings:
    outcome: Outcome
    note_down: list[Callable[[], None]] = field(default_factory=list)

    def tell(self, look: _Look, memory: Path, alarm_command: str) -> None:
        """Keep what was seen, then send the alarm and keep that it was sent."""
        seen = self.outcome.sessions
        about = {
            "sessions": len(seen),
            "unreadable": [s.name for s in seen if s.unreadable],
            "alarm_lines": len(self.outcome.alarm),
        }
        save(memory, _worth_keeping(look), _last_run(look.now, None, **about))
        if self.outcome.alarm and alarm_command:
            self._send(alarm_command)
        last_run = _last_run(look.now, self.outcome.exit_code(), **about)
        save(memory, _worth_keeping(look), last_run)

    def _send(self, alarm_command: str) -> None:
        try:
            run_alarm(alarm_command, "\n".join(self.outcome.alarm) + "\n")
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            # Nothing is noted down, so the next look sends it again.
            logger.error("the alarm command failed, nobody was told: %s", exc)
            self.outcome.alarm_failed = True
            return
        for note_down in self.note_down:
            note_down()


def _worth_keeping(look: _Look) -> dict[str, Record]:
    def fresh(record: Record) -> bool:
        last = max(
            record.over_at, record.told_at, record.note_told_at, record.nudged_at
        )
        return look.now - last < _FORGET_S

    return {
        name: record
        for name, record in look.records.items()
        if record.kind or record.open or record.note or record.nudges or fresh(record)
    }


def _look_at_all(
    look: _Look, patterns: Sequence[str], silence: _Silence, idle: Idle | None
) -> _Findings:
    def watched(name: str) -> bool:
        return any(fnmatchcase(name, pattern) for pattern in patterns)

    names = look.screens.names()
    outcome = Outcome([Session(name) for name in names if watched(name)])
    for session in outcome.sessions:
        look.see(session)
        if not session.unreadable:
            look.remember(session)
            if not session.question or session.question.kind != PERMISSION:
                look.records[session.name].no_at = 0.0
            look.act(session)
    pressed = [session for session in outcome.sessions if session.pressed]
    if pressed:
        look.look_again(pressed)

    findings = _Findings(outcome)
    seen = [s for s in outcome.sessions if not s.unreadable]
    tell = idle and IdleRound(idle, [(s.pane, look.records[s.name]) for s in seen])
    for session in outcome.sessions:
        if session.unreadable:
            continue
        record = look.records[session.name]
        if tell and not (session.question or session.works or session.pressed):
            told = tell.go_on(
                look.screens, session.name, session.pane, record, look.now, look.apply
            )
            session.details += [told] if told else []
        urgent = silence.judge(session, record, look.now)
        line = _line(session, record, urgent, look.now)
        if line:
            outcome.alarm.append(line[0])
            findings.note_down.append(line[1])
    for name in [n for n in look.records if watched(n) and n not in names]:
        if look.records[name].open:
            outcome.alarm.append(f"{name}: its session is gone")
            findings.note_down.append(lambda name=name: look.records.pop(name))
        else:
            del look.records[name]
    return findings


__all__ = ["Outcome", "Session", "check_screens"]
