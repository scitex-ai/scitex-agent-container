"""``sac accounts render-usage-page``: one HTML page on all AI accounts."""

from __future__ import annotations

from pathlib import Path

import click


def _pairs(ctx, param, values: tuple[str, ...]) -> dict[str, str]:
    """Read repeated ``NAME=VALUE`` options."""
    out = {}
    for value in values:
        name, sign, text = value.partition("=")
        if not (name and sign and text):
            raise click.BadParameter(f"{value!r} is not NAME=VALUE", ctx, param)
        out[name] = text
    return out


def _marks(ctx, param, values: tuple[str, ...]) -> list[dict]:
    """Read repeated ``TIME=TEXT`` options; a time must say its zone."""
    from datetime import datetime

    out = []
    for value in values:
        time, _, text = value.partition("=")
        try:
            at = datetime.fromisoformat(time.strip())
        except ValueError:
            at = None
        if at is None or not text.strip():
            raise click.BadParameter(f"{value!r} is not TIME=TEXT", ctx, param)
        if at.tzinfo is None:
            raise click.BadParameter(
                f"{time!r} has no time zone, for example +09:00", ctx, param
            )
        out.append({"at": at.isoformat(), "text": text.strip()})
    return out


def _zone(ctx, param, value: str | None):
    from zoneinfo import ZoneInfo

    try:
        return ZoneInfo(value) if value else None
    except (KeyError, ValueError, OSError):
        raise click.BadParameter(f"unknown time zone {value!r}", ctx, param) from None


@click.command("render-usage-page")
@click.option(
    "--out",
    type=click.Path(dir_okay=False, path_type=Path),
    help="The HTML file to write. Its folder must exist.",
)
@click.option("--json", "as_json", is_flag=True, help="Print the same data as JSON.")
@click.option(
    "--lang",
    type=click.Choice(["en", "ja"]),
    default="en",
    show_default=True,
    help="Language of the page.",
)
@click.option(
    "--timezone",
    "zone",
    callback=_zone,
    metavar="NAME",
    help="Time zone of the page, for example Asia/Tokyo. Default: this machine's.",
)
@click.option(
    "--label",
    "labels",
    multiple=True,
    callback=_pairs,
    metavar="NAME=TEXT",
    help="Show TEXT for the account, host or payee NAME. Repeatable.",
)
@click.option(
    "--mark",
    "marks",
    multiple=True,
    callback=_marks,
    metavar="TIME=TEXT",
    help="Draw a line through all accounts at TIME, for example "
    "2026-01-05T09:00+09:00=Audit. TIME needs its zone. Repeatable.",
)
@click.option(
    "--home",
    "home_globs",
    multiple=True,
    metavar="GLOB",
    help="Home folders whose conversations count. Repeatable. Default: your own "
    "and those of the agents under sac's scratch_root.",
)
@click.option(
    "--max-login-age",
    type=click.FloatRange(min=0),
    default=40,
    show_default=True,
    metavar="DAYS",
    help="Leave out logins that expired or were last renewed longer ago.",
)
@click.option(
    "--ledger",
    type=click.Path(exists=True, dir_okay=False, path_type=Path),
    help="CSV file with payments. Without it the page has no payments.",
)
@click.option("--ledger-category", metavar="WORD", help="Only rows with a cell WORD.")
@click.option(
    "--ledger-only",
    multiple=True,
    callback=_pairs,
    metavar="COLUMN=VALUE",
    help="Only rows with VALUE in COLUMN. Repeatable.",
)
@click.option(
    "--ledger-column",
    "ledger_columns",
    multiple=True,
    callback=_pairs,
    metavar="FIELD=COLUMN",
    help="Column that holds date, amount or payee, if it has another name.",
)
@click.option("--ledger-note", metavar="TEXT", help="Small text beside the heading.")
@click.option("--currency", metavar="TEXT", help="Currency shown over the amounts.")
@click.option(
    "--state",
    type=click.Path(file_okay=False, path_type=Path),
    metavar="DIR",
    help="Folder for the cache. Default: usage-page in sac's runtime folder.",
)
def render_usage_page_cmd(
    out,
    as_json,
    lang,
    zone,
    labels,
    marks,
    home_globs,
    max_login_age,
    ledger,
    ledger_category,
    ledger_only,
    ledger_columns,
    ledger_note,
    currency,
    state,
) -> None:
    """Write one HTML page: what is left on each AI account, and what was used.

    It shows for every stored Claude and Codex account what is left of the week
    and, on one time axis, resets, days without quota and the end of a cancelled
    plan. Below: extra credit, paid API keys, the models used in
    the last 7 days, the models you can use and, with --ledger, payments. Logins
    are only read, never renewed. A vendor that does not answer is shown with
    its last value and the time of that value. The page is not written if it
    would hold an e-mail address or a login.

    The first run reads a week of conversations and can take minutes.

    \b
    Example:
      $ sac accounts render-usage-page --out usage.html
      $ sac accounts render-usage-page --out usage.html --lang ja --timezone Asia/Tokyo
      $ sac accounts render-usage-page --json
    """
    import glob
    import json

    from .._account.usage_page import build
    from .._account.usage_page import ledger as ledger_file
    from .._account.usage_page.render import render_page
    from .._state import host_config
    from ..runtimes._secret_pool import read_pool

    if out is None and not as_json:
        raise click.UsageError("give --out FILE, --json or both")
    if out is not None and not out.absolute().parent.is_dir():
        raise click.UsageError(f"no folder {out.absolute().parent}")
    unknown = set(ledger_columns) - set(ledger_file.COLUMNS)
    if unknown:
        raise click.UsageError(
            f"--ledger-column knows {', '.join(ledger_file.COLUMNS)}, "
            f"not {', '.join(sorted(unknown))}"
        )
    homes = [Path(p) for pattern in home_globs for p in sorted(glob.glob(pattern))]
    if home_globs and not homes:
        raise click.UsageError("--home matches no folder")
    try:
        payments = ledger and {
            "note": ledger_note,
            "currency": currency,
            **ledger_file.read_payments(
                ledger,
                category=ledger_category,
                only=ledger_only,
                columns=ledger_columns,
                labels=labels,
            ),
        }
        data, logins = build.collect_data(
            state=state or build.default_state_dir(),
            host=host_config.load().canonical_host(),
            homes=homes,
            labels=labels,
            payments=payments,
            marks=marks,
            max_age_days=max_login_age,
            # As at launch, so that a timer without the shell's keys finds them.
            env=read_pool().env,
        )
        text = json.dumps(data, ensure_ascii=False, indent=2)
        build.check_output(text, logins)
        if out is not None:
            build.write_page(out, render_page(data, lang=lang, tz=zone), logins)
    except (ledger_file.LedgerError, build.UnsafeOutput, OSError) as exc:
        raise click.ClickException(f"nothing written: {exc}") from exc
    click.echo(text if as_json else f"Wrote {out}")


def register_render_usage_page_command(group) -> None:
    """Attach ``render-usage-page`` onto the ``accounts`` group."""
    group.add_command(render_usage_page_cmd)


__all__ = ["render_usage_page_cmd", "register_render_usage_page_command"]
