"""``sac accounts render-usage-page`` from the command line, without any account."""

import contextlib
import json
import os

import pytest
from click.testing import CliRunner

from scitex_agent_container._account.provider_usage_inventory import _ALIASES
from scitex_agent_container.cli_pkg.account_group import account


@pytest.fixture
def sac(tmp_path):
    """Run the command for an empty home, so that no vendor is asked."""
    # ``None`` takes a variable away while the command runs.
    env = dict.fromkeys(name for name in os.environ if _ALIASES.fullmatch(name))
    env |= dict.fromkeys(("SCITEX_GENAI_CODEX_HOMES", "CODEX_HOME", "SAC_SECRETS_ENVRC"))
    env |= {
        "HOME": str(tmp_path),
        "SCITEX_DIR": str(tmp_path / ".scitex"),
        "SCITEX_AGENT_CONTAINER_RUNTIME_DIR": str(tmp_path / "runtime"),
    }

    def run(*args):
        fixed = ["render-usage-page", "--home", str(tmp_path)]
        with contextlib.chdir(tmp_path):
            return CliRunner().invoke(account, [*fixed, *map(str, args)], env=env)

    return run


def test_the_page_is_written_in_the_chosen_language(sac, tmp_path):
    # Arrange
    out = tmp_path / "page.html"
    # Act
    sac("--out", out, "--lang", "ja")
    # Assert
    assert "登録したアカウントがない" in out.read_text(encoding="utf-8")


def test_json_alone_prints_the_data_and_writes_no_page(sac, tmp_path):
    # Arrange
    before = set(tmp_path.glob("*.html"))
    # Act
    result = sac("--json")
    # Assert
    assert (json.loads(result.stdout)["accounts"], set(tmp_path.glob("*.html"))) == ([], before)


def test_the_cache_lives_in_the_runtime_folder(sac, tmp_path):
    # Arrange
    folder = tmp_path / "runtime" / "usage-page"
    # Act
    sac("--json")
    # Assert
    assert sorted(path.name for path in folder.iterdir()) == ["answers.json", "last.json"]


def test_a_home_pattern_without_a_match_is_refused(tmp_path):
    # Arrange
    pattern = str(tmp_path / "nowhere-*")
    # Act
    result = CliRunner().invoke(account, ["render-usage-page", "--json", "--home", pattern])
    # Assert
    assert "--home matches no folder" in result.output


def test_the_ledger_options_reach_the_data(sac, tmp_path):
    # Arrange
    ledger = tmp_path / "ledger.csv"
    ledger.write_text("date,sum,payee,way\n2026-01-01,5,Alpha,out\n2026-01-01,6,Beta,in\n")
    options = ["--ledger-column", "amount=sum", "--ledger-only", "way=out", "--currency", "EUR"]
    # Act
    result = sac("--json", "--ledger", ledger, *options)
    # Assert
    assert json.loads(result.stdout)["payments"] == {
        "note": None,
        "currency": "EUR",
        "months": ["2026-01"],
        "payees": [{"payee": "Alpha", "amounts": [5]}],
        "total": [5],
    }


def test_marks_reach_the_data(sac):
    # Arrange
    mark = "2026-01-05T09:00+09:00=Audit = 1"
    # Act
    result = sac("--json", "--mark", mark)
    # Assert
    assert json.loads(result.stdout)["marks"] == [
        {"at": "2026-01-05T09:00:00+09:00", "text": "Audit = 1"}
    ]


def test_an_address_in_the_ledger_stops_the_page(sac, tmp_path):
    # Arrange
    ledger, out = tmp_path / "ledger.csv", tmp_path / "page.html"
    ledger.write_text("date,amount,payee\n2026-01-01,5,person@example.com\n")
    # Act
    result = sac("--out", out, "--ledger", ledger)
    # Assert
    assert (result.exit_code, out.exists()) == (1, False)


@pytest.mark.parametrize(
    ("args", "message"),
    [
        ([], "give --out FILE, --json or both"),
        (["--out", "missing/page.html"], "no folder"),
        (["--json", "--label", "work"], "is not NAME=VALUE"),
        (["--json", "--mark", "2026-01-05T09:00=Audit"], "has no time zone"),
        (["--json", "--mark", "soon=Audit"], "is not TIME=TEXT"),
        (["--json", "--mark", "2026-01-05T09:00+09:00"], "is not TIME=TEXT"),
        (["--json", "--timezone", "Nowhere/Land"], "unknown time zone"),
        (["--json", "--ledger-column", "price=x"], "not price"),
    ],
)
def test_wrong_options_are_explained(sac, args, message):
    # Arrange
    expected = message
    # Act
    result = sac(*args)
    # Assert
    assert expected in result.output
