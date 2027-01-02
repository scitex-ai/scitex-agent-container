"""The list as one HTML file without outside parts, for a screen and for a phone."""

from __future__ import annotations

import html
from collections import Counter
from collections.abc import Collection
from datetime import tzinfo

from . import _show as show
from ._fleet import Activity
from ._state import IDLE, QUESTION, UNKNOWN, WORKING
from ._view import DONE, IDLE_AFTER_MIN, RESTING, Host, Quota, Row, arrange
from ._words import WORDS

#: Percent left at which a bar turns amber, then red.
_LOW, _EMPTY = 25, 10
_COUNTED = (QUESTION, IDLE, WORKING, DONE, RESTING, UNKNOWN)
_STYLE = """
:root{color-scheme:light dark;--ink:#1e293b;--sub:#5b6878;--page:#f8fafc;--card:#fff;--rule:#e2e8f0;--band:#dbe2ea;
--question:#dc2626;--idle:#b45309;--working:#15803d;--full:#2f6f9f;--low:#d97706;--empty:#dc2626}
@media(prefers-color-scheme:dark){:root{--ink:#e5eaf0;--sub:#9aa7b6;--page:#11161d;--card:#1a212b;--rule:#2b3541;--band:#364250;
--question:#f87171;--idle:#fbbf24;--working:#4ade80;--full:#60a5d8;--low:#fbbf24;--empty:#f87171}}
*{box-sizing:border-box}body{margin:0;background:var(--page);color:var(--ink);font:15px/1.45 "Segoe UI","Yu Gothic UI","Hiragino Sans",Roboto,Arial,"Liberation Sans","Noto Sans CJK JP",sans-serif}
main{max-width:1080px;margin:0 auto;padding:20px 24px 48px}
header{display:flex;align-items:baseline;justify-content:space-between;gap:16px}h1{font-size:20px;margin:0}
time{color:var(--sub);font-variant-numeric:tabular-nums}time.old{color:var(--question);font-weight:700}
.sums{display:flex;flex-wrap:wrap;gap:4px 20px;margin:8px 0 14px}.sums span{white-space:nowrap;color:var(--c)}.sums b{font-size:22px;margin-right:5px}
.dot{display:inline-block;width:11px;height:11px;border-radius:50%;margin-right:8px;background:var(--c)}
tr,.sums span{--c:var(--sub)}.question{--c:var(--question)!important}.idle{--c:var(--idle)!important}.working{--c:var(--working)!important}
.unknown .dot{background:none;border:2px solid var(--c)}
table{border-collapse:collapse;width:100%;background:var(--card);border-radius:8px;overflow:hidden;box-shadow:0 1px 3px #0003}
.quota{margin-bottom:14px}.quota b{white-space:nowrap}th{font-size:12.5px;font-weight:400;color:var(--sub);text-align:left;padding:7px 12px;white-space:nowrap}
td{padding:8px 12px;border-top:1px solid var(--rule)}.who b{overflow-wrap:anywhere}
small{color:var(--sub);font-size:12.5px;font-weight:400}.who small{display:block;margin-left:19px}.phone{display:none!important}
.state{white-space:nowrap;color:var(--c);font-weight:700}.state small{display:block}
.n{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}.min{color:var(--c);font-weight:700}
.quota td{padding:6px 12px}.quota .left{width:38%}.left div{display:grid;grid-template-columns:1fr 28px;align-items:center;gap:8px;font-variant-numeric:tabular-nums}
.left div span:last-child{text-align:right}.bar{height:11px;border-radius:6px;background:var(--band);overflow:hidden}
.bar i{display:block;height:100%;background:var(--full)}.low i{background:var(--low)}.none i{background:var(--empty)}
.no{background:repeating-linear-gradient(135deg,var(--band) 0 4px,transparent 4px 8px)}
.rest{margin-top:16px;color:var(--sub);font-size:13.5px}.rest>*{margin:0;padding:3px 0}.rest b{color:var(--ink)}
summary{cursor:pointer}.rest div{padding:2px 0 6px 16px;overflow-wrap:anywhere}
@media(max-width:700px){main{padding:14px 12px 40px}.sums{gap:2px 16px}.quota td,.quota th{padding:6px 8px}.quota td:first-child,.quota th:first-child{padding-left:12px}.quota .left{width:34%}
.list thead,.list .wide{display:none}.phone{display:revert!important}.list,.list tbody{display:block}
.list tr{display:grid;grid-template-columns:minmax(0,1fr) auto auto;column-gap:8px;padding:8px 12px;border-top:1px solid var(--rule)}.list tr:first-child{border-top:0}
.list td{padding:0;border:0}.state{text-align:right;grid-column:2/4}.state small{display:inline;margin-left:6px}.sub{grid-column:1/3;color:var(--sub);font-size:12.5px;margin-left:19px;overflow-wrap:anywhere}.last{color:var(--sub);font-size:12.5px;align-self:end}}
"""
#: Loads itself anew, but not while somebody reads a folded part. A page of more than
#: 15 minutes ago shows its time in red.
_SCRIPT = (
    "const t=document.querySelector('time'),f=()=>t.classList.toggle('old',"
    "Date.now()/1e3-t.dataset.at>900);f();setInterval(f,3e4);"
    "setInterval(()=>document.querySelector('details[open]')||location.reload(),6e4)"
)


def _e(text: object) -> str:
    return html.escape(str(text))


def _bar(used: float | None) -> str:
    if used is None:
        bar = '<span class="bar no"></span>'
    else:
        rest = min(100.0, max(0.0, 100 - used))
        low = " none" if rest < _EMPTY else " low" if rest < _LOW else ""
        bar = f'<span class="bar{low}"><i style="width:{rest:.0f}%"></i></span>'
    return f"<div>{bar}<span>{show.left(used)}</span></div>"


def _folded(line: str, inside: list[str]) -> str:
    """``line`` is HTML, ``inside`` is text."""
    if not inside:
        return f"<p>{line}</p>"
    body = "".join(f"<div>{_e(text)}</div>" for text in inside)
    return f"<details><summary>{line}</summary>{body}</details>"


class _Page:
    def __init__(self, activity, lang, tz, idle_after, labels, resting):
        self.activity, self.lang, self.tz = activity, lang, tz
        self.words, self.labels = WORDS[lang], labels
        self.view = arrange(activity, idle_after=idle_after, resting=resting)
        self.names = show.names(activity.agents, labels)

    def html(self) -> str:
        at = self.activity.at
        title = self.words["title"]
        rows = "".join(map(self._row, self.view.rows))
        rows = f"{self._head()}{rows}</tbody></table>" if rows else ""
        return (
            f'<!DOCTYPE html><html lang="{self.lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f"<title>{title}</title><style>{_STYLE}</style></head><body><main>"
            f'<header><h1>{title}</h1><time data-at="{at:.0f}">'
            f"{show.local(at, self.tz):%m-%d %H:%M %Z}</time></header>"
            f"{self._sums()}{self._quota()}"
            f"{rows}"
            f"{self._rest()}</main><script>{_SCRIPT}</script></body></html>\n"
        )

    def _term(self, text: str) -> str:
        return self.words["terms"].get(text, text)

    def _name(self, account: str | None) -> str:
        if not account:
            return show.UNKNOWN
        return self._term(self.names.get(account, account))

    def _host(self, name: str) -> str:
        return self.labels.get(name, name)

    def _sums(self) -> str:
        count = Counter(row.state for row in self.view.rows)
        sums = "".join(
            f'<span class="{state}"><b>{count[state]}</b>'
            f"{self.words['states'][state]}</span>"
            for state in _COUNTED
            if count[state]
        )
        return f'<p class="sums">{sums}</p>'

    # --- accounts --------------------------------------------------------------

    def _quota(self) -> str:
        accounts = self.view.accounts
        if not accounts:
            return ""
        w = self.words
        hours = any(account.used_5h is not None for account in accounts)
        head = f"<th>{w['quota']}</th><th>{w['week']}</th>"
        head += f"<th>{w['hours']}</th>" if hours else ""
        rows = "".join(self._account(account, hours) for account in accounts)
        return f'<table class="quota"><tr>{head}</tr>{rows}</table>'

    def _account(self, account: Quota, hours: bool) -> str:
        host = (
            f"<br><small>{_e(self._host(account.host))}</small>" if account.host else ""
        )
        # An account without a 5-hour window has nothing to show there.
        five = "" if account.used_5h is None else _bar(account.used_5h)
        five = f'<td class="left">{five}</td>' if hours else ""
        return (
            f"<tr><td><small>{_e(account.vendor)}</small> "
            f"<b>{_e(self._name(account.name))}</b>{host}</td>"
            f'<td class="left">{_bar(account.used_7d)}</td>{five}</tr>'
        )

    # --- agents ----------------------------------------------------------------

    def _head(self) -> str:
        w = self.words
        return (
            f'<table class="list"><thead><tr><th>{w["agent"]}</th><th>{w["state"]}</th>'
            f'<th class="n">{w["idle"]}</th><th>{w["model"]}</th>'
            f'<th>{w["account"]}</th><th class="n">{w["last"]}</th></tr></thead><tbody>'
        )

    def _row(self, row: Row) -> str:
        agent = row.agent
        state = self.words["states"][row.state]
        idle = show.idle(agent) if row.state == IDLE else ""
        minutes = self.words["minutes"].format(count=idle) if idle else ""
        note = f"<small>{_e(self._term(agent.note))}</small>" if agent.note else ""
        host, model = self._host(agent.host), show.model(agent)
        account = self._name(agent.account)
        where = f"{host} · {'sac' if agent.sac else 'tmux'}"
        return (
            f'<tr class="{row.state}"><td class="who"><i class="dot"></i>'
            f'<b>{_e(agent.name)}</b><small class="wide">{_e(where)}</small></td>'
            f'<td class="state">{state}<span class="phone"> {minutes}</span>{note}</td>'
            f'<td class="n min wide">{idle}</td><td class="wide">{_e(model)}</td>'
            f'<td class="account wide">{_e(account)}</td>'
            f'<td class="sub phone">{_e(" · ".join((host, model, account)))}</td>'
            f'<td class="n last">{_e(show.clock(agent, self.activity.at, self.tz))}</td></tr>'
        )

    # --- the rest --------------------------------------------------------------

    def _rest(self) -> str:
        lines = [self._line(host) for host in self.view.hosts]
        if self.view.elsewhere:
            text = self.words["elsewhere"].format(count=len(self.view.elsewhere))
            names = self.words["join"].join(agent.name for agent in self.view.elsewhere)
            lines.append(_folded(text, [names]))
        return f'<div class="rest">{"".join(lines)}</div>' if lines else ""

    def _line(self, host: Host) -> str:
        w = self.words
        groups = [
            (w[key].format(count=len(names)), names)
            for key in ("unread", "stopped", "recorded")
            if (names := getattr(host, key))
        ]
        parts = [w["silent"]] if host.silent else []
        parts += [w["partly"]] if host.problems else []
        parts += [text for text, _ in groups]
        inside = [f"{text}: {w['join'].join(names)}" for text, names in groups]
        line = f"<b>{_e(self._host(host.name))}</b> {_e(w['join'].join(parts))}"
        return _folded(line, [*inside, *host.problems])


def render_page(
    activity: Activity,
    *,
    lang: str = "en",
    tz: tzinfo | None = None,
    idle_after: float = IDLE_AFTER_MIN,
    labels: dict[str, str] | None = None,
    resting: Collection[str] = (),
) -> str:
    """``labels`` replace the names of accounts and hosts; ``resting`` names agents."""
    return _Page(activity, lang, tz, idle_after, labels or {}, resting).html()


__all__ = ["render_page"]
