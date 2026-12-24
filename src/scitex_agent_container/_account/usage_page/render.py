"""The page itself: the collected data as one HTML file without outside parts."""

from __future__ import annotations

import html
from datetime import datetime, tzinfo

from .files import epoch
from .timeline import STYLE as TIMELINE_STYLE
from .timeline import Timeline
from .words import WORDS

STYLE = """
:root{--ink:#1E293B;--sub:#52606D;--rule:#CBD5DF;--band:#EEF3F7;--accent:#154B70;--full:#B91C1C}
*{box-sizing:border-box}body{margin:0;color:var(--ink);background:#fff;font:15px/1.6 "Yu Gothic","YuGothic","Hiragino Sans","Noto Sans CJK JP",sans-serif}
main{max-width:1080px;margin:0 auto;padding:20px 20px 60px}h1{font-size:24px;margin:6px 0 2px}h1 small{font-size:13px;font-weight:400;color:var(--sub);margin-left:12px}
h2{font-size:17px;margin:34px 0 8px}h2 small{font-size:13px;font-weight:400;color:var(--sub);margin-left:8px}
table{border-collapse:collapse;width:100%}th{font-size:12.5px;font-weight:400;color:var(--sub);text-align:left;padding:4px 10px 4px 0;border-bottom:1px solid var(--rule)}
td{padding:9px 10px 9px 0;border-bottom:1px solid var(--rule);white-space:nowrap}td small{color:var(--sub);margin-left:6px}.n{text-align:right;font-variant-numeric:tabular-nums}
.bar{height:18px;background:var(--band);border-radius:3px;min-width:160px;width:100%;overflow:hidden}.bar i{display:block;height:100%;background:var(--accent)}
.w{width:36%}.wrap{overflow-x:auto}
.line{margin:10px 0 0;font-size:14px}
.unit::before{content:"（"}.unit::after{content:"）"}
@media(max-width:640px){main{padding:14px 14px 50px}td,th{padding-right:8px;font-size:13px}td small{display:block;margin:0}.w{width:auto}.w .bar{width:48px;min-width:48px}
th{word-break:keep-all}.unit{display:block;white-space:nowrap}.unit::before,.unit::after{content:none}}
.chips span{display:inline-block;border:1px solid var(--rule);border-radius:4px;padding:1px 8px;margin:0 6px 6px 0;font-size:13px;color:var(--sub)}.chips .on{background:var(--accent);border-color:var(--accent);color:#fff}
"""

#: An answer older than this is shown with its time.
OLD_AFTER = 1800
_VENDORS = {"opencode-go": "OpenCode", "commandcode": "Command Code"}


def render_page(data: dict, *, lang: str = "en", tz: tzinfo | None = None) -> str:
    return _Page(data, lang, tz).html()


def e(text) -> str:
    return html.escape(str(text))


def _bar(percent: float) -> str:
    width = min(100, max(0, percent))
    return f'<div class="bar"><i style="width:{width:.1f}%"></i></div>'


def _numbers(cells, tag: str = "td") -> str:
    return "".join(f'<{tag} class="n">{cell}</{tag}>' for cell in cells)


def _amount(value: int | float) -> str:
    return f"{value:,}" if isinstance(value, int) else f"{value:,.2f}"


class _Page:
    def __init__(self, data: dict, lang: str, tz: tzinfo | None):
        self.data, self.lang, self.tz, self.words = data, lang, tz, WORDS[lang]
        self.now = epoch(data["generated_at"])

    def html(self) -> str:
        w, now = self.words, self._local(self.now)
        body = [
            f"<h1>{w['title']}<small>"
            f"{w['updated'].format(time=f'{now:%Y-%m-%d %H:%M}')}</small></h1>",
            self._accounts(),
            self._holders(),
            *self._keys(),
            self._used(),
            self._usable(),
            self._payments(),
        ]
        return (
            f'<!DOCTYPE html><html lang="{self.lang}"><head><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            f'<meta http-equiv="refresh" content="300"><title>{w["title"]}</title>'
            f"<style>{STYLE}{TIMELINE_STYLE}</style></head><body><main>{''.join(body)}</main></body></html>"
        )

    # --- small parts ---------------------------------------------------------

    def _local(self, seconds: float) -> datetime:
        if self.tz is None:
            return datetime.fromtimestamp(seconds).astimezone()
        return datetime.fromtimestamp(seconds, self.tz)

    def _time(self, value, clock: bool = True) -> str:
        seconds = epoch(value)
        if seconds is None:
            return "—"
        at = self._local(seconds)
        day = self.words["day"].format(
            weekday=self.words["weekdays"][at.weekday()],
            day=at.day,
            month=self.words["months"][at.month - 1],
        )
        return f"{day} {at:%H:%M}" if clock else day

    def _age(self, row: dict) -> str:
        """The time of an old answer, else nothing."""
        asked = epoch(row["asked_at"])
        if asked is None or self.now - asked <= OLD_AFTER:
            return ""
        return f"<small>{self.words['value_of'].format(time=self._time(row['asked_at']))}</small>"

    def _heading(self, name: str, note: str | None) -> str:
        small = f"<small>{e(note)}</small>" if note else ""
        return f"<h2>{self.words[name]}{small}</h2>"

    @staticmethod
    def _table(head: str, rows: str) -> str:
        return f'<div class="wrap"><table><tr>{head}</tr>{rows}</table></div>'

    # --- accounts --------------------------------------------------------------

    def _accounts(self) -> str:
        """One row per account: name, battery, days."""
        heading = self._heading("accounts", self.words["accounts_note"])
        rows = sorted(
            self.data["accounts"], key=lambda r: (r["vendor"], r["used_pct"] or 0)
        )
        if not rows:
            return f'{heading}<p class="line">{self.words["no_accounts"]}</p>'
        days = Timeline(rows, self.data["marks"], self.now, self.words, self._local)
        body = "".join(self._account(row, days) for row in rows)
        return f'{heading}<div class="days">{days.head()}{body}</div>{days.legend()}'

    def _account(self, row: dict, days: Timeline) -> str:
        name = f"{row['vendor']} {row['label']}"
        who = f"{e(row['vendor'])} <b>{e(row['label'])}</b><small>{e(row['plan'] or '')}</small>"
        for limit in row["model_limits"] or []:
            # A trace of use would read "100% left".
            if round(limit["used_pct"] or 0) > 0:
                text = self.words["model_limit"].format(
                    model=e(limit["model"]), percent=f"{100 - limit['used_pct']:.0f}%"
                )
                who += f'<small class="more">{text}</small>'
        return (
            f'<div class="acc"><div class="who">{who}</div>'
            f"{self._battery(row)}{days.strip(row, name)}</div>"
        )

    def _battery(self, row: dict) -> str:
        w, used = self.words, row["used_pct"]
        if used is None:
            why = self._error(row["error"])
            return (
                f'<div class="left"><span class="cell"></span>{w["unknown"]}'
                f"<small>{why}</small></div>"
            )
        left = f"{100 - used:.0f}%"
        speed = e(f"{w['left'].format(percent=left)}. {self._forecast(row['forecast'])}")
        low = " low" if used >= 90 else ""
        return (
            f'<div class="left" title="{speed}"><span class="cell{low}" role="img" '
            f'aria-label="{speed}"><i style="width:{100 - used:.1f}%"></i></span>'
            f"<b>{w['left'].format(percent=left)}</b>{self._age(row)}</div>"
        )

    def _error(self, code: str | None) -> str:
        if not code:
            return ""
        if code.startswith("http-"):
            return e(f"HTTP {code[5:]}")
        return e(self.words["errors"].get(code, code))

    def _forecast(self, forecast: dict) -> str:
        w, state = self.words, forecast["state"]
        if state == "runs_out":
            return w["full_at"].format(time=self._time(forecast["full_at"]))
        if state == "spare":
            return w["spare"].format(percent=forecast["spare_pct"])
        texts = {"reached": w["limit_reached"], "early": w["too_early"]}
        return texts.get(state) or w["no_forecast"]

    def _holders(self) -> str:
        """Accounts with extra credit, and with a gift."""
        parts = [
            f"{self.words[key]} <b>{self._who(key)}</b>" for key in ("credit", "gift")
        ]
        return f'<p class="line">{"　".join(parts)}</p>'

    def _who(self, key: str) -> str:
        w, names = self.words, {True: [], False: [], None: []}
        for row in self.data["accounts"]:
            names[row[key]].append(e(f"{row['vendor']} {row['label']}"))
        if names[True]:
            text = w["join"].join(names[True])
        elif names[False]:
            text = w["none"]
        else:
            return w["unknown"]
        if names[None]:
            text += w["unknown_for"].format(names=w["join"].join(names[None]))
        return text

    def _keys(self):
        """Paid API keys: how many work, and what is left on them."""
        w, keys = self.words, self.data["api_keys"]
        for vendor in sorted({key["vendor"] for key in keys}):
            mine = [key for key in keys if key["vendor"] == vendor]
            good = [key for key in mine if key["usable"]]
            unknown = sum(key["usable"] is None for key in mine)
            text = w["keys"].format(
                vendor=e(_VENDORS.get(vendor, vendor)), all=len(mine), good=len(good)
            )
            if unknown:
                text += w["keys_unknown"].format(count=unknown)
            for key in good:
                if key["month_left_pct"] is not None:
                    text += w["keys_month"].format(
                        percent=key["month_left_pct"],
                        day=self._time(key["month_resets_at"], clock=False),
                    )
            times = [key for key in mine if key["asked_at"]]
            if times:
                text += self._age(min(times, key=lambda key: epoch(key["asked_at"])))
            yield f'<p class="line">{text}</p>'

    # --- models ------------------------------------------------------------------

    def _used(self) -> str:
        w, models = self.words, self.data["models_used"]
        top = max((row["output_tokens"] for row in models), default=0) or 1
        shown = [row for row in models if row["output_tokens"] >= top / 100]
        rest = [row for row in models if row["output_tokens"] < top / 100]
        if rest:
            sums = {
                key: sum(row[key] for row in rest)
                for key in ("output_tokens", "answers", "answers_24h")
            }
            shown.append({"model": w["others"].format(count=len(rest)), **sums})
        head = f"<th>{w['model']}</th><th>{w['output']}</th>" + _numbers(
            (w["output_tokens"], w["answers"], w["answers_24h"]), "th"
        )
        body = "".join(
            f"<tr><td>{e(row['model'])}</td>"
            f'<td class="w">{_bar(100 * row["output_tokens"] / top)}</td>'
            + _numbers(
                (
                    f"{row['output_tokens'] / w['token_unit']:,.0f}",
                    f"{row['answers']:,}",
                    f"{row['answers_24h']:,}",
                )
            )
            + "</tr>"
            for row in shown
        )
        note = w["models_used_note"].format(host=self.data["host"])
        text = self._heading("models_used", note) + self._table(head, body)
        unread = self.data["conversation_files"]["unread"]
        if unread:
            text += f'<p class="line">{w["files_unread"].format(count=unread)}</p>'
        return text

    def _usable(self) -> str:
        w, used = self.words, {row["model"] for row in self.data["models_used"]}
        text = self._heading("models_usable", w["models_usable_note"])
        for vendor, models in self.data["models_usable"].items():
            if models is None:
                chips = w["models_unknown"].format(vendor=e(vendor))
            else:
                chips = "".join(
                    f'<span class="{"on" if model in used else ""}">{e(model)}</span>'
                    for model in models
                )
            text += f'<p class="chips">{chips}</p>'
        return text

    # --- payments ------------------------------------------------------------------

    def _payments(self) -> str:
        w, paid = self.words, self.data["payments"]
        if not paid or not paid["months"]:
            return ""
        currency = (
            w["currency"].format(currency=e(paid["currency"]))
            if paid["currency"]
            else ""
        )
        head = f"<th>{w['payee']}</th>" + _numbers(
            (
                w["month"].format(
                    name=w["months"][int(month[5:]) - 1], currency=currency
                )
                for month in paid["months"]
            ),
            "th",
        )
        body = "".join(
            f"<tr><td>{e(row['payee'])}</td>{_numbers(map(_amount, row['amounts']))}</tr>"
            for row in paid["payees"]
        )
        total = _numbers(f"<b>{_amount(value)}</b>" for value in paid["total"])
        body += f"<tr><td><b>{w['total']}</b></td>{total}</tr>"
        return self._heading("payments", paid["note"]) + self._table(head, body)


__all__ = ["render_page"]
