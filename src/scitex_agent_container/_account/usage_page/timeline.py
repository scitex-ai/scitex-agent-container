"""The days of every account on one shared axis, in plain HTML and CSS.

All positions are percent of the axis, so one drawing fits every width. Labels
must not touch each other on the narrowest screen (:data:`NARROW` pixels); a
label has a fixed size, so on a wider screen it only gets more room.
"""

from __future__ import annotations

import html
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta

from .files import epoch

DAY = 86400
WEEK = 7 * DAY
AHEAD = 32 * DAY
#: Width of the axis on a phone of 360 px.
NARROW = 320

STYLE = """
.days{position:relative;--side:340px;padding-top:4px}
.over{position:absolute;top:4px;bottom:0;left:var(--side);right:14px;pointer-events:none}
.axis{position:relative;margin:0 14px 0 var(--side);border-bottom:1px solid var(--rule)}
.axis span,.when{position:absolute;font-size:11px;line-height:14px;white-space:nowrap;color:var(--sub)}
.axis .text{overflow:hidden;text-overflow:ellipsis;color:var(--ink);background:#fff;z-index:2;padding:0 3px}
.axis .now{color:var(--accent);font-weight:700}
.axis i{position:absolute;bottom:0;width:1px;height:4px;background:var(--rule)}.axis i.mon{height:8px;background:var(--sub)}
.over i{position:absolute;bottom:0;width:0;border-left:1px dashed #64748B}.over i.now{border-left:2px solid var(--accent)}
.acc{display:grid;grid-template-columns:200px 140px 1fr;align-items:center;border-bottom:1px solid var(--rule);padding:7px 0}
.who{position:relative;z-index:1;overflow-wrap:anywhere;padding-right:10px}.who small,.left small{color:var(--sub);margin-left:6px}.who .more{display:block;margin:0;font-size:12px}
.left{position:relative;z-index:1;display:flex;align-items:center;flex-wrap:wrap;padding-right:16px;white-space:nowrap}.left small{margin:0;white-space:normal}
.cell{position:relative;width:52px;height:20px;border:1.5px solid var(--sub);border-radius:4px;padding:1.5px;margin-right:11px;background:#fff}
.cell::after{content:"";position:absolute;right:-5px;top:4px;width:3px;height:9px;background:var(--sub);border-radius:0 2px 2px 0}
.cell i{display:block;height:100%;background:var(--accent);border-radius:1px}.cell.low i{background:var(--full)}
.time{position:relative;height:38px;margin-right:14px}
.plan,.out,.dot,.cross{position:absolute;top:19px;transform:translateY(-50%)}
.plan{left:0;height:10px;background:#C9DCEA;border-radius:2px}.plan.on::after{content:"";position:absolute;left:100%;top:-4px;border:9px solid transparent;border-left:11px solid #C9DCEA;border-right:0}
.out{height:10px;min-width:2px;background:var(--full);z-index:1}
.dot{width:12px;height:12px;border-radius:50%;background:var(--accent);border:1.5px solid #fff;transform:translate(-50%,-50%);z-index:2}.dot.later{opacity:.35}
.cross{color:var(--full);font-size:22px;line-height:18px;font-weight:700;transform:translate(-50%,-50%);z-index:3}
.when{color:var(--full);font-weight:700;z-index:3}
.legend{display:flex;flex-wrap:wrap;gap:4px 20px;margin:10px 0 0;font-size:12.5px;color:var(--sub)}.legend>span{display:inline-flex;align-items:center;gap:7px}
.legend .key{position:relative;display:inline-block;width:26px;height:18px}.legend .key>*{top:9px}.legend .key.one{width:14px}
@media(max-width:760px){.days{--side:0px}.acc{grid-template-columns:1fr auto}.time{grid-column:1/-1}
.acc{align-items:stretch;padding-top:0}.who,.left{background:#fff;padding-top:7px}.left{padding-right:0}}
"""


@dataclass(frozen=True)
class Axis:
    """Seconds to percent. ``start`` is 0 and ``end`` is 100."""

    start: float
    end: float

    @classmethod
    def around(cls, accounts: list[dict], now: float) -> Axis:
        """From the first start of a week that still runs to 32 days ahead."""
        resets = [epoch(row["resets_at"]) for row in accounts]
        starts = [
            at - WEEK for at in resets if at is not None and now < at < now + WEEK
        ]
        return cls(min(starts, default=now - DAY), now + AHEAD)

    def at(self, seconds: float) -> float:
        share = 100 * (seconds - self.start) / (self.end - self.start)
        return round(min(100.0, max(0.0, share)), 3)

    def holds(self, seconds: float) -> bool:
        return self.start <= seconds <= self.end


@dataclass(frozen=True)
class Shapes:
    """What is drawn for one account; positions in percent, times in seconds."""

    plan_to: float
    arrow: bool
    #: ``(position, time)`` of the end of the plan, if it lies on the axis.
    cross: tuple[float, float] | None
    #: ``(position, time, later)``: ``later`` ones follow from the first.
    resets: list[tuple[float, float, bool]]
    #: ``(position, width, from, to)`` of the time without quota.
    out: tuple[float, float, float, float] | None


def shapes(row: dict, axis: Axis, now: float) -> Shapes:
    cancelled = row["plan_state"] == "ends"
    ends = epoch(row["plan_ends_at"]) if cancelled else None
    last = axis.end if ends is None else min(ends, axis.end)
    resets, first = [], epoch(row["resets_at"])
    at = first
    while at is not None and at <= last:
        if at >= axis.start:
            resets.append((axis.at(at), at, at != first))
        at += WEEK
    return Shapes(
        plan_to=axis.at(last),
        arrow=not cancelled,
        cross=None if ends is None or ends > axis.end else (axis.at(ends), ends),
        resets=resets,
        out=_out(row["forecast"] or {}, first, last, axis, now),
    )


def _out(forecast: dict, reset, last: float, axis: Axis, now: float):
    begin = {"reached": now, "runs_out": epoch(forecast.get("full_at"))}.get(
        forecast.get("state")
    )
    if begin is None or reset is None:
        return None
    end = min(reset, last)
    if begin >= end:
        return None
    left = axis.at(begin)
    return left, round(axis.at(end) - left, 3), begin, end


# --- labels ----------------------------------------------------------------------


def width(text: str) -> float:
    """Percent of the narrowest axis that ``text`` takes, generously."""
    wide = sum(unicodedata.east_asian_width(char) in "WFA" for char in text)
    return 100 * (11 * wide + 6.6 * (len(text) - wide) + 8) / NARROW


@dataclass(frozen=True)
class Label:
    text: str
    left: float
    right: float
    line: int
    css: str


def beside(text: str, at: float) -> tuple[float, float, str]:
    """Put a label right of ``at``, or left of it where the edge is near."""
    size = width(text)
    if at + size > 100 and at > 50:
        left = max(0.0, at - size)
        return left, at, f"right:{100 - at:.3f}%;max-width:{at:.3f}%"
    right = min(100.0, at + size)
    return at, right, f"left:{at:.3f}%;max-width:{100 - at:.3f}%"


def place(labels: list[tuple[str, float]]) -> list[Label]:
    """Give each label the first line on which it touches no other one."""
    placed: list[Label] = []
    for text, at in labels:
        left, right, css = beside(text, at)
        line = 0
        while any(
            other.line == line and left < other.right and other.left < right
            for other in placed
        ):
            line += 1
        placed.append(Label(text, left, right, line, css))
    return placed


def _day_css(text: str, at: float) -> str:
    """Over its tick, but inside the axis."""
    half = width(text) / 2
    if at < half:
        return "left:0"
    if at + half > 100:
        return "right:0"
    return f"left:{at:.3f}%;transform:translateX(-50%)"


# --- drawing -----------------------------------------------------------------------


class Timeline:
    """Draws the axis once, and one strip per account."""

    def __init__(
        self,
        accounts: list[dict],
        marks: list[dict],
        now: float,
        words: dict,
        local: Callable[[float], datetime],
    ):
        self.axis, self.now, self.words = Axis.around(accounts, now), now, words
        self.local = local
        self.marks = sorted(
            (at, mark["text"])
            for mark in marks
            if self.axis.holds(at := epoch(mark["at"]))
        )

    def day(self, seconds: float) -> str:
        at = self.local(seconds)
        month = self.words["months"][at.month - 1]
        return self.words["short_day"].format(month=month, day=at.day)

    def time(self, seconds: float) -> str:
        at = self.local(seconds)
        day = self.words["day"].format(
            weekday=self.words["weekdays"][at.weekday()],
            day=at.day,
            month=self.words["months"][at.month - 1],
        )
        return f"{day} {at:%H:%M %Z}"

    # --- the axis and its lines

    def head(self) -> str:
        """Texts of the vertical lines, days with ticks, and the lines."""
        lines = [("now", self.words["now"], self.now)]
        lines += [("mark", text, at) for at, text in self.marks]
        placed = place([(text, self.axis.at(at)) for _, text, at in lines])
        rows = max(label.line for label in placed) + 1
        texts = over = ""
        for (kind, text, at), label in zip(lines, placed, strict=True):
            top = 15 * label.line
            title = html.escape(f"{text} {self.time(at)}")
            texts += (
                f'<span class="text {kind}" style="top:{top}px;{label.css}" '
                f'title="{title}">{html.escape(text)}</span>'
            )
            over += f'<i class="{kind}" style="left:{self.axis.at(at):.3f}%;top:{top}px"></i>'
        height = 15 * rows + 26
        return (
            f'<div class="axis" style="height:{height}px">{texts}{self._days()}</div>'
            f'<div class="over" aria-hidden="true">{over}</div>'
        )

    def _days(self) -> str:
        out, first = "", self.local(self.axis.start)
        for number in range(1, 60):
            date = first.date() + timedelta(days=number)
            midnight = datetime(date.year, date.month, date.day, tzinfo=first.tzinfo)
            if not self.axis.holds(midnight.timestamp()):
                break
            at, monday = self.axis.at(midnight.timestamp()), date.weekday() == 0
            out += f'<i{" class=mon" if monday else ""} style="left:{at:.3f}%"></i>'
            if monday:
                text = self.day(midnight.timestamp())
                out += f'<span style="bottom:9px;{_day_css(text, at)}">{text}</span>'
        return out

    # --- one account

    def strip(self, row: dict, name: str) -> str:
        w, drawn = self.words, shapes(row, self.axis, self.now)
        plan = self.plan(row)
        said = [plan]
        parts = (
            f'<span class="plan{" on" if drawn.arrow else ""}" '
            f'style="width:{drawn.plan_to:.3f}%" title="{html.escape(plan)}"></span>'
        )
        if drawn.out:
            left, wide, begin, end = drawn.out
            text = w["out_from_to"].format(begin=self.time(begin), end=self.time(end))
            said.append(text)
            parts += (
                f'<span class="out" style="left:{left:.3f}%;width:{wide:.3f}%" '
                f'title="{text}"></span>'
            )
        for left, at, later in drawn.resets:
            text = w["later_reset_at" if later else "reset_at"].format(
                time=self.time(at)
            )
            if not later:
                said.append(text)
            parts += (
                f'<span class="dot{" later" if later else ""}" '
                f'style="left:{left:.3f}%" title="{text}"></span>'
            )
        parts += self._end(row, drawn, plan)
        label = html.escape(f"{name}: {'. '.join(said)}")
        return f'<div class="time" role="img" aria-label="{label}">{parts}</div>'

    def _end(self, row: dict, drawn: Shapes, plan: str) -> str:
        """The red cross with its date, or only the date when it is far away."""
        ends = epoch(row["plan_ends_at"]) if row["plan_state"] == "ends" else None
        if ends is None:
            return ""
        date = self.day(ends)
        if drawn.cross is None:
            return f'<span class="when" style="top:0;right:0">{date} ×</span>'
        at = drawn.cross[0]
        # 9 px beside the cross; on its left side above the strip and its circles.
        _, right, css = beside(f"{date}  ", at)
        place_at = (
            "margin-left:9px;top:12px" if right > at else "margin-right:9px;top:0"
        )
        return (
            f'<span class="cross" style="left:{at:.3f}%" title="{html.escape(plan)}">×</span>'
            f'<span class="when" style="{css};{place_at}">{date}</span>'
        )

    def plan(self, row: dict) -> str:
        w, state = self.words["plans"], row["plan_state"]
        at = {"ends": "plan_ends_at", "renews": "plan_renews_at"}.get(state)
        when = epoch(row[at]) if at else None
        if at and when is None:
            text = w[f"{state}_unknown"]
        else:
            text = w[state or "unknown"].format(time=when and self.time(when))
        asked = epoch(row["plan_asked_at"])
        if asked is not None and self.now - asked > DAY:
            text += f" ({self.words['value_of'].format(time=self.time(asked))})"
        return text

    def legend(self) -> str:
        w = self.words["legend"]
        keys = (
            ("plan", "", '<span class="plan on" style="width:15px"></span>'),
            ("reset", " one", '<span class="dot" style="left:50%"></span>'),
            ("end", " one", '<span class="cross" style="left:50%">×</span>'),
            ("out", "", '<span class="out" style="left:0;width:100%"></span>'),
        )
        return (
            '<div class="legend">'
            + "".join(
                f'<span><span class="key{css}" aria-hidden="true">{sign}</span>{w[key]}</span>'
                for key, css, sign in keys
            )
            + "</div>"
        )


__all__ = ["STYLE", "Axis", "Shapes", "Timeline", "place", "shapes", "width"]
