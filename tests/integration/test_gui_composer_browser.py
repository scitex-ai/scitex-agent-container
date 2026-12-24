"""Browser regressions for dashboard composer navigation; no live messages."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

pytestmark = pytest.mark.integration

playwright = pytest.importorskip("playwright.sync_api")
LEAF = Path(__file__).resolve().parents[2] / "src/scitex_agent_container/_django"
SCRIPT = LEAF / "static/scitex_agent_container/js/fleet-details.js"


@pytest.fixture
def browser_page():
    with playwright.sync_playwright() as engine:
        executable = os.environ.get("SCITEX_TEST_CHROMIUM")
        browser = engine.chromium.launch(**({"executable_path": executable} if executable else {}))
        page = browser.new_page()
        yield page
        browser.close()


def mount_composer(page, kind, outcome, action="/alpha/message"):
    requests = []
    html = f'''<div class="agents-app" data-page="fleet" data-fleet-state="ok">
      <div data-role="fleet-chat-body">
      <form method="post" action="{action}" data-composer="{kind}">
        <input name="dispatch_id" value="stable-test-dispatch">
        <textarea name="message"></textarea><button type="submit">Send</button>
      </form></div><div data-role="fleet-detail-body"></div></div>'''

    def respond(route):
        request = route.request
        if request.method == "POST":
            requests.append({"url": request.url, "accept": request.headers.get("accept", ""), "body": request.post_data})
            if outcome == "transport":
                route.abort("failed")
            elif outcome == "refusal":
                route.fulfill(status=502, json={"ok": False, "message": "Endpoint unavailable."})
            else:
                route.fulfill(json={"ok": True})
        elif "partial=1" in request.url:
            route.fulfill(content_type="text/html", body='<div data-role="chat-thread">Updated thread</div><form class="chat-composer" data-composer="dm" action="/alpha/message"><textarea name="message"></textarea><button type="submit">Send</button></form>')
        else:
            route.fulfill(content_type="text/html", body=html)

    page.route("https://dashboard.example/**", respond)
    page.goto("https://dashboard.example/")
    page.add_script_tag(path=str(SCRIPT))
    return requests


@pytest.mark.parametrize("kind", ["fleet-dm", "dm"])
def test_confirmed_enter_clears_draft_without_leaving_dashboard(browser_page, kind):
    # Arrange — confirmed acceptance may clear the submitted draft.
    page = browser_page
    requests = mount_composer(page, kind, "success")
    area = page.locator("textarea").first
    area.fill("Disposable browser fixture")
    # Act — native keyboard dispatch, rather than calling the handler directly.
    area.press("Enter")
    page.wait_for_function("document.querySelector('textarea').value === ''")
    # Assert
    assert (page.url, len(requests), requests[0]["accept"], area.input_value()) == (
        "https://dashboard.example/", 1, "application/json", "",
    )


@pytest.mark.parametrize("kind", ["fleet-dm", "dm"])
@pytest.mark.parametrize("outcome", ["refusal", "transport"])
def test_unconfirmed_enter_preserves_draft_and_dashboard(browser_page, kind, outcome):
    # Arrange — neither an explicit refusal nor an uncertain transport clears text.
    page = browser_page
    requests = mount_composer(page, kind, outcome)
    area = page.locator("textarea").first
    area.fill("Disposable browser fixture")
    # Act
    area.press("Enter")
    page.locator("[data-composer-error]:visible").wait_for()
    # Assert
    assert (page.url, len(requests), requests[0]["accept"], area.input_value()) == (
        "https://dashboard.example/", 1, "application/json", "Disposable browser fixture",
    )


def test_missing_target_never_posts_current_dashboard(browser_page):
    # Arrange — transient unselected/retargeting form must fail closed.
    page = browser_page
    requests = mount_composer(page, "fleet-dm", "success", action="")
    page.locator("textarea").first.fill("Keep my draft")
    # Act
    page.locator("textarea").first.press("Enter")
    page.locator("[data-composer-error]:visible").wait_for()
    # Assert
    assert (page.url, requests, page.locator("textarea").first.input_value()) == (
        "https://dashboard.example/", [], "Keep my draft",
    )


def test_shift_enter_inserts_newline_without_sending(browser_page):
    # Arrange
    page = browser_page
    requests = mount_composer(page, "fleet-dm", "success")
    area = page.locator("textarea").first
    area.fill("Line one")
    # Act
    area.press("Shift+Enter")
    # Assert
    assert (requests, area.input_value()) == ([], "Line one\n")


def test_uncertain_send_is_not_repeated_by_enter(browser_page):
    # Arrange — the network may fail after the server accepted a dispatch.
    page = browser_page
    requests = mount_composer(page, "fleet-dm", "transport")
    area = page.locator("textarea").first
    area.fill("Keep uncertain draft")
    # Act — retrying the identical draft must not repeat an ambiguous send.
    area.press("Enter")
    page.wait_for_function("document.querySelector('form').dataset.sending === 'false'")
    area.press("Enter")
    page.wait_for_function("document.querySelector('[data-composer-error]').textContent.includes('will not be sent again')")
    # Assert
    assert (len(requests), area.input_value(), page.url) == (1, "Keep uncertain draft", "https://dashboard.example/")


def test_detail_fragment_keeps_natural_height_inside_fleet(browser_page):
    # Arrange — live details are nested inside the viewport-fitted fleet page.
    page = browser_page
    css = (LEAF / "static/scitex_agent_container/agents.css").read_text()
    page.set_content(f'<style>{css}</style><div class="agents-app" data-page="fleet" style="height:500px"><div class="agents-app agents-app--fragment" data-page="detail">Details content</div></div>')
    # Act
    geometry = page.locator('[data-page="detail"]').evaluate("e => ({display: getComputedStyle(e).display, height: e.getBoundingClientRect().height})")
    # Assert — it must not inherit the outer full-height flex column contract.
    assert geometry["display"] == "block" and geometry["height"] < 100


@pytest.mark.parametrize("width", [960, 1440])
def test_fleet_chat_and_details_fill_their_sdk_grid_tracks(browser_page, width):
    """Grid-owned DM surfaces must not retain the SDK's narrow rail width."""
    from importlib.resources import files

    # Arrange
    # Use the actual shared rail stylesheet, including its fixed navigation width.
    sidebar = files("scitex_sdk").joinpath(
        "ui/static/scitex_sdk/ui/css/shell/stx-shell-sidebar.css"
    ).read_text()
    leaf = (LEAF / "static/scitex_agent_container/agents.css").read_text()
    page = browser_page
    page.set_viewport_size({"width": width, "height": 700})
    # Load shared CSS last to cover the host's real stylesheet ordering.
    page.set_content(f'''<style>{leaf}</style><style>{sidebar}</style>
      <div class="agents-app"><div class="agents-3col"
        style="display:grid;grid-template-columns:200px minmax(0,1fr) 320px;height:500px">
        <section data-stx-pane="fleet">Agents</section>
        <section data-stx-pane="chat"><div class="agents-chat-pane stx-shell-sidebar">DM</div></section>
        <section data-stx-pane="detail"><div class="agents-detail-pane stx-shell-sidebar">Details</div></section>
      </div></div>''')
    # Act
    # Both surfaces occupy their allocated tracks instead of leaving blank space.
    widths = page.locator('[data-stx-pane]:not([data-stx-pane="fleet"])').evaluate_all(
        "es => es.map(e => [e.getBoundingClientRect().width, e.firstElementChild.getBoundingClientRect().width])"
    )
    # Assert
    assert all(abs(track - surface) < 1 for track, surface in widths)


def mount_two_agents(page):
    """A fleet page with a local agent (alpha), another one (gamma) and a
    cross-host agent (beta). Returns the list of posted addresses."""
    posts = []
    rows = "".join(
        f'<tr class="agent-row{extra}" data-agent-name="{name}">'
        f'<td>{name}<a href="/{name}/">Inspect</a></td></tr>'
        for name, extra in (("alpha", ""), ("gamma", ""), ("beta", " cross"))
    )
    html = f"""<div class="agents-app" data-page="fleet" data-fleet-state="ok">
      <table data-fleet-table><tbody>{rows}</tbody></table>
      <div data-role="fleet-chat-body">
      <form method="post" data-composer="fleet-dm">
        <input name="dispatch_id" value="stable-test-dispatch">
        <textarea name="message" disabled></textarea>
        <button type="submit" disabled>Send</button>
      </form></div><div data-role="fleet-detail-body"></div></div>"""

    def respond(route):
        request = route.request
        if request.method == "POST":
            posts.append(request.url)
            route.fulfill(json={"ok": True})
        elif "partial=1" in request.url:
            name = request.url.split("/")[3]
            route.fulfill(
                content_type="text/html",
                body=f'<div data-role="chat-thread">Thread of {name}</div>'
                f"<p>Details of {name}</p>",
            )
        else:
            route.fulfill(content_type="text/html", body=html)

    page.route("https://dashboard.example/**", respond)
    page.goto("https://dashboard.example/")
    page.add_script_tag(path=str(SCRIPT))
    return posts


def choose(page, name):
    page.locator(f'tr[data-agent-name="{name}"] td').click(position={"x": 4, "y": 4})


def shown_thread(page, name):
    page.locator(f"[data-role='chat-thread']:text('Thread of {name}')").wait_for()


def composer_state(page):
    return page.locator('form[data-composer="fleet-dm"]').evaluate(
        "f => [f.getAttribute('action'), f.querySelector('textarea').disabled,"
        " f.querySelector('button').disabled, f.querySelector('textarea').value]"
    )


def test_a_cross_host_agent_does_not_keep_the_address_of_the_agent_before(browser_page):
    # Arrange
    page = browser_page
    mount_two_agents(page)
    choose(page, "alpha")
    shown_thread(page, "alpha")
    page.locator("textarea").first.fill("Keep my draft")
    # Act
    choose(page, "beta")
    shown_thread(page, "beta")
    # Assert
    assert composer_state(page) == [None, True, True, "Keep my draft"]


def test_a_local_agent_can_be_written_to_after_a_cross_host_agent(browser_page):
    # Arrange
    page = browser_page
    mount_two_agents(page)
    choose(page, "beta")
    shown_thread(page, "beta")
    # Act
    choose(page, "alpha")
    shown_thread(page, "alpha")
    # Assert
    assert composer_state(page) == ["/alpha/message", False, False, ""]


def test_a_late_answer_does_not_bring_back_the_agent_before(browser_page):
    # Arrange — the answer for alpha is held back until gamma is shown.
    page = browser_page
    mount_two_agents(page)
    held = []
    page.route("https://dashboard.example/alpha/?partial=1", held.append)
    with page.expect_request("**/alpha/?partial=1"):
        choose(page, "alpha")
    choose(page, "gamma")
    shown_thread(page, "gamma")
    # Act
    with page.expect_response("**/alpha/?partial=1") as answer:
        held[0].fulfill(
            content_type="text/html",
            body='<div data-role="chat-thread">Thread of alpha</div><p>Details</p>',
        )
    answer.value.finished()
    page.evaluate("() => new Promise((done) => setTimeout(done, 50))")
    # Assert
    assert (
        composer_state(page)[0],
        page.locator("[data-role='chat-thread']").inner_text(),
    ) == ("/gamma/message", "Thread of gamma")


def test_the_recipient_changes_before_the_details_have_loaded(browser_page):
    # Arrange — "Inspect in Details" loads without a click on the row.
    page = browser_page
    mount_two_agents(page)
    choose(page, "alpha")
    shown_thread(page, "alpha")
    held = []
    page.route("https://dashboard.example/gamma/?partial=1", held.append)
    # Act
    with page.expect_request("**/gamma/?partial=1"):
        page.evaluate("() => { loadIntoPanel('/gamma/?partial=1'); }")
    # Assert
    assert composer_state(page)[0] == "/gamma/message"


EXCHANGE = "xch_20261224T000000Z_gui_fixture_abcdef"
RUNNING = {"state": "running", "final": False, "message": "Working on it."}
FINISHED = {"state": "finished", "final": True, "message": "It has finished."}
FAILED = {"state": "failed", "final": True, "message": "It has failed."}


def accept_messages(page, *answers):
    """Every message is accepted; the exchange then gives ``answers`` in turn,
    the last one again and again. Returns the addresses asked."""
    asked = []

    def accept(route):
        route.fulfill(
            json={
                "ok": True,
                "state": "accepted",
                "message": "Accepted; completion is pending.",
                "exchange_id": EXCHANGE,
            }
        )

    def report(route):
        answer = answers[min(len(asked), len(answers) - 1)]
        asked.append(route.request.url)
        if answer is None:
            route.fulfill(status=502, content_type="text/html", body="Bad gateway")
        else:
            route.fulfill(json=answer)

    page.route("https://dashboard.example/*/message", accept)
    page.route("https://dashboard.example/*/exchanges/*", report)
    return asked


def send_to(page, name):
    choose(page, name)
    shown_thread(page, name)
    page.locator("textarea").first.fill("Disposable browser fixture")
    page.locator("textarea").first.press("Enter")
    notice(page, "Accepted; completion is pending.").wait_for()


def notice(page, text):
    return page.locator(f"[data-composer-error]:visible:text-is('{text}')")


def let_time_pass(page, minutes):
    """Move the clock of the page; the short real wait lets answers arrive.
    A step is shorter than the time limit of one request (20 s), which runs on
    the same clock."""
    for _ in range(4 * minutes):
        page.clock.run_for(15_000)
        page.wait_for_timeout(30)


def test_an_accepted_message_is_followed_until_it_has_finished(browser_page):
    # Arrange
    page = browser_page
    mount_two_agents(page)
    asked = accept_messages(page, RUNNING, FINISHED)
    # Act
    send_to(page, "alpha")
    notice(page, "It has finished.").wait_for()
    # Assert
    assert asked == [f"https://dashboard.example/alpha/exchanges/{EXCHANGE}"] * 2


def test_a_failed_message_is_shown_as_an_error(browser_page):
    # Arrange
    page = browser_page
    mount_two_agents(page)
    accept_messages(page, FAILED)
    # Act
    send_to(page, "alpha")
    notice(page, "It has failed.").wait_for()
    # Assert
    assert notice(page, "It has failed.").get_attribute("class") == "agents-bannor err"


def test_an_answer_that_cannot_be_read_does_not_end_the_following(browser_page):
    # Arrange
    page = browser_page
    mount_two_agents(page)
    asked = accept_messages(page, None, FINISHED)
    # Act
    send_to(page, "alpha")
    notice(page, "It has finished.").wait_for()
    # Assert
    assert len(asked) == 2


def test_a_result_is_not_shown_under_another_agent(browser_page):
    # Arrange — the answer about alpha is held back until gamma is shown.
    page = browser_page
    mount_two_agents(page)
    accept_messages(page, FINISHED)
    held = []
    page.route("https://dashboard.example/alpha/exchanges/*", held.append)
    with page.expect_request("**/alpha/exchanges/*"):
        send_to(page, "alpha")
    choose(page, "gamma")
    shown_thread(page, "gamma")
    # Act
    with page.expect_response("**/alpha/exchanges/*") as answer:
        held[0].fulfill(json=FINISHED)
    answer.value.finished()
    page.evaluate("() => new Promise((done) => setTimeout(done, 50))")
    # Assert
    assert page.locator("[data-composer-error]:visible").count() == 0


def test_nothing_is_asked_about_an_agent_that_is_no_longer_shown(browser_page):
    # Arrange
    page = browser_page
    page.clock.install()
    mount_two_agents(page)
    asked = accept_messages(page, RUNNING)
    send_to(page, "alpha")
    choose(page, "gamma")
    shown_thread(page, "gamma")
    asked.clear()
    # Act
    let_time_pass(page, 5)
    # Assert
    assert asked == []


def test_the_page_stops_asking_after_a_while(browser_page):
    # Arrange
    page = browser_page
    page.clock.install()
    mount_two_agents(page)
    asked = accept_messages(page, RUNNING)
    send_to(page, "alpha")
    # Act
    let_time_pass(page, 20)
    # Assert
    assert (
        len(asked),
        "No result yet" in page.locator("[data-composer-error]").inner_text(),
    ) == (20, True)


def test_the_page_stops_asking_when_it_is_left(browser_page):
    # Arrange
    page = browser_page
    page.clock.install()
    mount_two_agents(page)
    asked = accept_messages(page, RUNNING)
    send_to(page, "alpha")
    page.evaluate("() => window.dispatchEvent(new PageTransitionEvent('pagehide'))")
    asked.clear()
    # Act
    let_time_pass(page, 5)
    # Assert
    assert asked == []
