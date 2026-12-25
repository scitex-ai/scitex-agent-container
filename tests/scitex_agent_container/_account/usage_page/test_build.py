"""From stored accounts to one file, and the guard before it."""

import json
from contextlib import suppress

import pytest

from scitex_agent_container._account.usage_page.build import (
    UnsafeOutput,
    check_output,
    collect_data,
    write_page,
)
from scitex_agent_container._account.usage_page.render import render_page

from .conftest import CLAUDE_USAGE


@pytest.fixture
def collected(home, state, now, vendors):
    def run(**options):
        return collect_data(
            state=state,
            host="host-1",
            home=home,
            homes=[home],
            now=now,
            env={},
            opener=vendors.opener,
            **options,
        )

    return run


def test_labels_replace_account_and_host_names(collected):
    # Arrange
    labels = {"work-example": "work", "host-1": "the host"}
    # Act
    data, _ = collected(labels=labels)
    # Assert
    assert (data["accounts"][0]["label"], data["host"]) == ("work", "the host")


def test_the_forecast_follows_from_use_and_reset(collected):
    # Arrange: 4 of 7 days have passed with 40.4 % used
    data, _ = collected()
    # Act
    forecast = data["accounts"][0]["forecast"]
    # Assert
    assert (forecast["state"], round(forecast["spare_pct"], 1)) == ("spare", 29.3)


def test_the_codex_models_come_from_the_list_codex_keeps(collected, home):
    # Arrange
    models = [{"slug": "gpt-a", "visibility": "list"}, {"slug": "gpt-b", "visibility": "hide"}]
    (home / ".codex").mkdir()
    (home / ".codex" / "models_cache.json").write_text(json.dumps({"models": models}))
    # Act
    data, _ = collected()
    # Assert
    assert data["models_usable"] == {"Claude": ["claude-b", "claude-a"], "Codex": ["gpt-a"]}


def test_the_data_is_plain_json(collected):
    # Arrange
    data, _ = collected()
    # Act
    back = json.loads(json.dumps(data))
    # Assert
    assert back == data


@pytest.mark.parametrize("lang", ["en", "ja"])
def test_a_full_page_passes_the_guard(collected, tmp_path, lang):
    # Arrange
    data, logins = collected()
    out = tmp_path / "page.html"
    # Act
    write_page(out, render_page(data, lang=lang), logins)
    # Assert
    assert out.read_text(encoding="utf-8").endswith("</html>")


@pytest.mark.parametrize("bad", ["person@example.com", "Bearer abc", "sk-ant-abc", "eyJhbGciOiJIUzI1NiJ9"])
def test_the_guard_refuses_without_repeating_the_value(bad):
    # Arrange
    text = f"<p>{bad}</p>"
    # Act
    try:
        said = check_output(text)
    except UnsafeOutput as refusal:
        said = f"refused: {refusal}"
    # Assert
    assert said.startswith("refused: ") and bad not in said


def test_a_vendor_that_echoes_the_login_stops_the_page(collected, vendors, home, tmp_path):
    # Arrange
    login = json.loads(next(home.rglob(".credentials.json")).read_text())
    name = login["claudeAiOauth"]["accessToken"]
    limits = [{"percent": 1, "scope": {"model": {"display_name": name}}}]
    vendors.replies["/api/oauth/usage"] = (200, {**CLAUDE_USAGE, "limits": limits})
    data, logins = collected()
    # Act
    with suppress(UnsafeOutput):
        write_page(tmp_path / "page.html", render_page(data), logins)
    # Assert
    assert not (tmp_path / "page.html").exists()
