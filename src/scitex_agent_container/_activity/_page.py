"""The list as one HTML file without outside parts, for a screen and for a phone."""

from __future__ import annotations

import html
from collections import Counter
from datetime import tzinfo

from . import _show as show
from ._fleet import Activity
from ._look import Agent
from ._state import STATES, STOPPED_STATE, UNKNOWN

#: Percent left at which a bar turns amber, then red.
_LOW, _EMPTY = 25, 10
_STYLE = """
:root{color-scheme:light dark;--ink:#1e293b;--sub:#5b6878;--page:#f8fafc;--card:#fff;--rule:#e2e8f0;--band:#dbe2ea;
--question:#dc2626;--idle:#b45309;--working:#15803d;--unknown:#64748b;--stopped:#64748b;--full:#2f6f9f;--low:#d97706;--empty:#dc2626}
@media(prefers-color-scheme:dark){:root{--ink:#e5eaf0;--sub:#9aa7b6;--page:#11161d;--card:#1a212b;--rule:#2b3541;--band:#364250;
--question:#f87171;--idle:#fbbf24;--working:#4ade80;--unknown:#94a3b8;--stopped:#94a3b8;--full:#60a5d8;--low:#fbbf24;--empty:#f87171}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:15px/1.45 "Segoe UI","Yu Gothic UI","Hiragino Sans",Roboto,Arial,"Liberation Sans","Noto Sans CJK JP",sans-serif}
main{max-width:1080px;margin:0 auto;padding:20px 24px 48px}
header{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 18px;margin-bottom:14px}h1{font-size:20px;margin:0}
time{color:var(--sub);font-variant-numeric:tabular-nums}time.old{color:var(--question);font-weight:700}
.sum{white-space:nowrap}.sum b{font-size:17px;margin-right:4px}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:8px;background:var(--c)}
.question{--c:var(--question)}.idle{--c:var(--idle)}.working{--c:var(--working)}.unknown{--c:var(--unknown)}.stopped{--c:var(--stopped)}
.unknown .dot,.stopped .dot{background:none;border:2px solid var(--c)}
table{border-collapse:collapse;width:100%;background:var(--card);border-radius:8px;overflow:hidden;box-shadow:0 1px 3px #0003}
th{font-size:12.5px;font-weight:400;color:var(--sub);text-align:left;padding:8px 12px;white-space:nowrap}
td{padding:10px 12px;border-top:1px solid var(--rule)}.who b{overflow-wrap:anywhere}
small{color:var(--sub);font-size:12.5px;font-weight:400}.who small{display:block;margin-left:19px}
.state{white-space:nowrap;color:var(--c);font-weight:700}.state small{display:block}.unit{display:none}
.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.min{font-size:17px;font-weight:700}
.bars{min-width:200px}.bars div{display:grid;grid-template-columns:26px 1fr 30px;align-items:center;gap:6px;font-size:12.5px;font-variant-numeric:tabular-nums}
.bars div span:last-child{text-align:right}.bar{height:9px;border-radius:5px;background:var(--band);overflow:hidden}
.bar i{display:block;height:100%;background:var(--full)}.low i{background:var(--low)}.none i{background:var(--empty)}
.no{background:repeating-linear-gradient(135deg,var(--band) 0 4px,transparent 4px 8px)}
.rest{margin:18px 0 0;display:flex;flex-wrap:wrap;gap:6px 18px}.rest span{overflow-wrap:anywhere}.bad{color:var(--question)}
@media(max-width:700px){main{padding:14px 12px 40px}thead{display:none}table,tbody{display:block}
tr{display:grid;grid-template-columns:minmax(0,1fr) 92px;gap:3px 12px;padding:11px 12px;border-top:1px solid var(--rule)}tr:first-child{border-top:0}
td{padding:0;border:0}td:empty{display:none}.who{grid-area:1/1}.state{grid-area:1/2;text-align:right}
.model{grid-area:2/1;margin-left:19px;font-size:13.5px}.min{grid-area:2/2;font-size:15px}.min .unit{display:inline;font-weight:400}
.state{white-space:normal}.bars{grid-area:3/1;margin-left:19px;min-width:0}.bars div{grid-template-columns:26px 1fr 40px}.bars div span:last-child::after{content:" %"}.last{grid-area:3/2;align-self:end;color:var(--sub);font-size:13.5px}}
"""
#: A page of more than 15 minutes ago shows its time in red.
_SCRIPT = (
    "const t=document.querySelector('time'),f=()=>t.classList.toggle('old',"
    "Date.now()/1e3-t.dataset.at>900);f();setInterval(f,3e4)"
)
_HEAD = (
    '<th>Agent</th><th>State</th><th class="n">Idle (min)</th><th>Model, effort</th>'
    '<th>{}</th><th class="n">Last activity</th>'
)


def _e(text: object) -> str:
    return html.escape(str(text))


def _bar(name: str, used: float | None) -> str:
    if used is None:
        bar = '<span class="bar no"></span>'
    else:
        rest = min(100.0, max(0.0, 100 - used))
        low = " none" if rest < _EMPTY else " low" if rest < _LOW else ""
        bar = f'<span class="bar{low}"><i style="width:{rest:.0f}%"></i></span>'
    return f"<div><span>{name}</span>{bar}<span>{show.left(used)}</span></div>"


def _account(agent: Agent, short: dict[str, str], quota: bool) -> str:
    name = _e(show.account(agent, short))
    if not quota:
        return f'<td class="bars">{name}</td>'
    bars = f"{_bar('5 h', agent.used_5h)}{_bar('7 d', agent.used_7d)}"
    return f'<td class="bars"><small>{name}</small>{bars}</td>'


def _row(agent: Agent, now: float, tz: tzinfo | None, account: str) -> str:
    state = agent.state if agent.state in STATES else UNKNOWN
    idle = show.idle(agent)
    minutes = f'{idle}<span class="unit"> min</span>' if idle else ""
    note = f"<small>{_e(agent.note)}</small>" if agent.note else ""
    who = f"{agent.host} · {'sac' if agent.sac else 'tmux'}"
    return (
        f'<tr class="{state}"><td class="who"><i class="dot"></i><b>{_e(agent.name)}</b>'
        f'<small>{_e(who)}</small></td><td class="state">{state}{note}</td>'
        f'<td class="n min">{minutes}</td><td class="model">{_e(show.model(agent))}</td>'
        f'{account}<td class="n last">{_e(show.clock(agent, now, tz))}</td></tr>'
    )


def _rest(spans: list[str]) -> str:
    return f'<p class="rest">{"".join(spans)}</p>' if spans else ""


def render_page(activity: Activity, *, tz: tzinfo | None = None) -> str:
    now = activity.at
    count = Counter(agent.state for agent in activity.agents)
    sums = "".join(
        f'<span class="sum {state}"><i class="dot"></i><b>{count[state]}</b>{state}</span>'
        for state in STATES
        if count[state]
    )
    short = show.short_names(activity.agents)
    rows = [
        _row(agent, now, tz, _account(agent, short, activity.quota))
        for agent in activity.agents
        if agent.state != STOPPED_STATE
    ]
    stopped = [
        f'<span class="stopped"><i class="dot"></i>{_e(agent.name)} '
        f"<small>{_e(agent.host)}</small></span>"
        for agent in activity.agents
        if agent.state == STOPPED_STATE
    ]
    head = _HEAD.format("Quota left (%)" if activity.quota else "Account")
    table = (
        f"<table><thead><tr>{head}</tr></thead><tbody>{''.join(rows)}</tbody></table>"
    )
    records = show.elsewhere(activity)
    records = [f"<small>{_e(records)}</small>"] if records else []
    problems = [f'<span class="bad">{_e(text)}</span>' for text in activity.problems]
    return (
        '<!DOCTYPE html><html lang="en"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        '<meta http-equiv="refresh" content="60">'
        f"<title>Agents</title><style>{_STYLE}</style></head><body><main>"
        f'<header><h1>Agents</h1>{sums}<time data-at="{now:.0f}">'
        f"{show.local(now, tz):%m-%d %H:%M}</time></header>{table if rows else ''}"
        f"{_rest(stopped)}{_rest(records)}{_rest(problems)}"
        f"</main><script>{_SCRIPT}</script></body></html>\n"
    )


__all__ = ["render_page"]
