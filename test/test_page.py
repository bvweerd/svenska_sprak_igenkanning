"""The page in a real browser with a simulated microphone, against the real web server."""

import re

import pytest
from axe_playwright_python.sync_playwright import Axe
from playwright.sync_api import expect, sync_playwright

from conftest import TEXT, Trainer, write_wav

SCREENS = {"phone": {"width": 375, "height": 812}, "desktop": {"width": 1440, "height": 900}}


@pytest.fixture(scope="session")
def browser():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(
            args=[
                "--use-fake-ui-for-media-stream",
                "--use-fake-device-for-media-stream",
                "--autoplay-policy=no-user-gesture-required",
            ]
        )
        yield browser
        browser.close()


@pytest.fixture
def context(browser, request):
    options = getattr(request, "param", {"viewport": SCREENS["phone"]})
    context = browser.new_context(permissions=["microphone"], locale="nl-NL", **options)
    context.set_default_timeout(15000)
    yield context
    context.close()


@pytest.fixture
def page(context, trainer):
    page = context.new_page()
    page.problems = []
    page.on("pageerror", lambda e: page.problems.append(str(e)))
    page.on("console", lambda m: page.problems.append(m.text) if m.type == "error" else None)
    page.goto(trainer.url)
    expect(page.locator("#text")).to_have_text(TEXT)
    yield page
    assert not page.problems


def button(page, name):
    return page.get_by_role("button", name=name)


def record(page):
    button(page, "Opnemen").click()
    expect(page.get_by_role("status")).to_contain_text("Lees nu voor")
    page.wait_for_function("parseFloat(document.querySelector('#meter-bar').style.width) >= 0")
    page.wait_for_timeout(400)  # Audio to record; there is nothing on the page to wait for
    button(page, "Stop").click()


def result(page):
    return page.locator("#verdict-heading")


def check_layout(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "the page scrolls sideways"
    report = Axe().run(page, options={"resultTypes": ["violations"]})
    serious = [v for v in report.response["violations"] if v["impact"] in ("serious", "critical")]
    assert not serious, report.generate_report()


@pytest.mark.parametrize(
    "context",
    [{"viewport": size, "color_scheme": scheme} for size in SCREENS.values() for scheme in ("light", "dark")],
    indirect=True,
    ids=[f"{size}-{scheme}" for size in SCREENS for scheme in ("light", "dark")],
)
def test_record_and_read_the_result(page, trainer, models):
    folder = trainer.data / "voorbeeld"
    folder.mkdir(parents=True)
    write_wav(folder / "A-H01-huset-1.wav")
    (folder / "A-H01-huset-1.json").write_text(
        '{"tekst": "%s", "woorden": [[0.0, 0.2, "hej"], [0.2, 0.4, "mitt"]]}' % TEXT, encoding="utf-8"
    )
    models.heard, models.wrong_phones = TEXT.replace("stort", "svart"), {4}
    check_layout(page)
    record(page)
    expect(result(page)).to_be_visible()
    expect(page.get_by_text("„stort” werd „svart” verstaan")).to_be_visible()
    button(page, "Mitt").first.click()
    expect(page.locator("#word-info")).to_contain_text("niets opvallends")
    expect(button(page, re.compile("^Stuk 1: Goed"))).to_have_attribute("aria-current", "true")
    check_layout(page)
    button(page, "Volgende").last.click()
    expect(page.locator("#text")).to_have_text("Jag heter Fleur.")
    expect(result(page)).to_be_hidden()


def test_result_goes_to_the_user_who_recorded(page, trainer, models):
    models.go.clear()
    record(page)
    expect(page.get_by_role("status")).to_contain_text(re.compile("Analyseren|wachtrij"))
    page.get_by_label("Wie oefent er?").select_option("Björn")
    models.go.set()
    expect(page.locator("#history")).to_be_hidden()
    page.wait_for_function("followed.size === 0")
    expect(result(page)).to_be_hidden()
    expect(button(page, "Stuk 1: nog niet opgenomen")).to_be_visible()
    page.get_by_label("Wie oefent er?").select_option("Anna")
    expect(button(page, "Stuk 1: Uitstekend")).to_be_visible()


def test_choices_are_locked_while_recording(page):
    button(page, "Opnemen").dblclick()
    expect(page.get_by_role("status")).to_contain_text("Lees nu voor")
    expect(page.get_by_label("Wie oefent er?")).to_be_disabled()
    page.keyboard.press("ArrowRight")
    expect(page.locator("#text")).to_have_text(TEXT)
    page.wait_for_timeout(400)
    button(page, "Stop").click()
    expect(result(page)).to_be_visible()
    expect(page.get_by_label("Wie oefent er?")).to_be_enabled()
    expect(page.locator("#history-list button")).to_have_count(1)


def test_recording_is_not_lost_when_the_server_is_away(page, trainer):
    page.route("**/api/opname*", lambda route: route.abort())
    record(page)
    expect(page.get_by_role("status")).to_contain_text("geen verbinding met de server")
    page.unroute("**/api/opname*")
    button(page, "Nog eens versturen").click()
    expect(result(page)).to_be_visible()
    page.problems = [p for p in page.problems if "ERR_FAILED" not in p]


def test_failed_analysis_can_be_repeated(page, trainer, models):
    models.go.clear()
    record(page)
    expect(page.get_by_role("status")).to_contain_text(re.compile("Analyseren|wachtrij"))
    meta = next((trainer.data / "opnames/anna").glob("*.meta.json"))
    content = meta.read_text(encoding="utf-8")
    (trainer.data / "opnames/anna" / meta.name.replace(".meta.json", ".tmp")).mkdir()  # Makes writing the result fail
    models.go.set()
    expect(page.get_by_role("status")).to_have_text("De analyse is mislukt.")
    (trainer.data / "opnames/anna" / meta.name.replace(".meta.json", ".tmp")).rmdir()
    assert meta.read_text(encoding="utf-8") == content
    button(page, "Opnieuw analyseren").click()
    expect(result(page)).to_be_visible()


def test_no_microphone(context, trainer):
    page = context.new_page()
    page.add_init_script("""navigator.mediaDevices.getUserMedia =
        () => Promise.reject(new DOMException('Permission denied', 'NotAllowedError'))""")
    page.goto(trainer.url)
    button(page, "Opnemen").click()
    expect(page.get_by_role("status")).to_contain_text("Sta de microfoon toe")
    expect(button(page, "Opnemen")).to_be_enabled()


def test_choose_a_text(page):
    page.get_by_label("Site").select_option("B1–B2 · Svenska övningar B")
    expect(page.locator("#text")).to_have_text("Vad jobbar du med?")
    page.reload()
    expect(page.locator("#text")).to_have_text("Vad jobbar du med?")


def test_page_opened_before_the_server_answers(context, trainer: Trainer):
    page = context.new_page()
    page.route("**/api/teksten", lambda route: route.abort())
    page.goto(trainer.url)
    expect(page.locator("#text")).to_contain_text("geen verbinding met de server")
    expect(button(page, "Opnemen")).to_be_disabled()


def test_recording_waits_for_the_text(context, trainer: Trainer):
    page = context.new_page()
    held = []
    page.route("**/api/anna/voortgang", held.append)  # A slow server: the page does not know the piece yet
    with page.expect_request("**/api/anna/voortgang"):
        page.goto(trainer.url)
    expect(button(page, "Opnemen")).to_be_disabled()
    held[0].continue_()
    expect(page.locator("#text")).to_have_text(TEXT)
    expect(button(page, "Opnemen")).to_be_enabled()
