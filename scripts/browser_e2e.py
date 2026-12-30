"""Chromium E2E for the isolated Pentice booking desk."""

import json
import os
from pathlib import Path
from urllib.parse import urlparse

from playwright.sync_api import expect, sync_playwright

BASE = os.environ.get("BASE_URL")
if not BASE:
    raise SystemExit("Set BASE_URL to the isolated check stack; the normal demo is never an E2E target.")
parsed_base = urlparse(BASE)
if parsed_base.hostname in {"localhost", "127.0.0.1", "::1"} and parsed_base.port == 8000:
    raise SystemExit("Refusing to mutate the ordinary localhost:8000 demo. Use scripts/check.sh.")

OUTPUT = Path(os.getenv("SCREENSHOT_DIR", "artifacts"))
OUTPUT.mkdir(parents=True, exist_ok=True)


def assert_no_horizontal_overflow(page, width):
    assert not page.evaluate("document.documentElement.scrollWidth > innerWidth"), (
        f"Horizontal document overflow at {width}px"
    )


def contrast_samples(page):
    return page.evaluate(
        """() => {
          function rgb(value) {
            const parts = value.match(/[\\d.]+/g);
            return parts ? parts.slice(0, 3).map(Number) : [0, 0, 0];
          }
          function luminance(color) {
            return color.map(channel => {
              channel /= 255;
              return channel <= .04045 ? channel / 12.92 : ((channel + .055) / 1.055) ** 2.4;
            }).reduce((sum, channel, index) => sum + channel * [.2126, .7152, .0722][index], 0);
          }
          function background(element) {
            for (let current = element; current; current = current.parentElement) {
              const color = getComputedStyle(current).backgroundColor;
              if (color !== 'rgba(0, 0, 0, 0)' && color !== 'transparent') return color;
            }
            return getComputedStyle(document.body).backgroundColor;
          }
          const selectors = [
            '#page-title', '.desk-note', 'label[for="reservation-id"]',
            '#reservation-id', '#create-booking', '.scenario-picker legend',
            '.mode-option', '#sender-status', '#sender-detail', '#receipt-state',
            '.guest-empty h2', '.guest-empty p', '.receipt h2', '.receipt-subheading',
            '.receipt-data dt', '#receipt-confirmation-code', '#activity-title',
            '.activity-heading > p:last-child', '#scope-session', '#scope-history'
          ];
          return selectors.map(selector => {
            const element = document.querySelector(selector);
            if (!element || !element.getClientRects().length) return null;
            const style = getComputedStyle(element);
            const foreground = luminance(rgb(style.color));
            const back = luminance(rgb(background(element)));
            return {selector, ratio: (Math.max(foreground, back) + .05) / (Math.min(foreground, back) + .05)};
          }).filter(Boolean);
        }"""
    )


def booking_posts(requests):
    return [request for request in requests if request["method"] == "POST" and request["path"] == "/bookings"]


def activity_row(page, reservation_id):
    return page.locator(f'#activity-rows tr[data-reservation="{reservation_id}"]')


def session_counts(page):
    return {
        name: page.locator(f"#session-{name}").inner_text()
        for name in ("created", "confirmed", "pending")
    }


def api_totals(page):
    return page.evaluate("fetch('/demo/state?limit=1').then(response => response.json()).then(data => data.totals)")


def check_row_once(page, reservation_id):
    expect(activity_row(page, reservation_id)).to_have_count(1)


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    context = browser.new_context(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce")
    page = context.new_page()
    failures = []
    requests = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.on("request", lambda request: requests.append({"method": request.method, "path": urlparse(request.url).path}))
    page.goto(BASE, wait_until="domcontentloaded")

    expect(page.locator("#system-state")).to_have_text("Connected", timeout=15000)
    expect(page.locator("#service-alert")).to_be_hidden()
    expect(page.locator("#booking-form")).to_be_visible()
    expect(page.locator("#guest-empty")).to_be_visible()
    expect(page.locator("#guest-receipt")).to_be_hidden()
    expect(page.locator("#create-booking")).to_be_enabled()
    expect(page.locator("#create-booking")).to_contain_text("Send confirmation")
    expect(page.locator("#sender-status")).to_have_text("Ready to send.")
    expect(page.locator("#new-session")).to_be_disabled()
    expect(page.locator("#activity-rows tr")).to_have_count(0)
    assert session_counts(page) == {"created": "0", "confirmed": "0", "pending": "0"}
    expect(page.locator("details, summary")).to_have_count(0)
    expect(page.locator("#mode-normal")).to_be_checked()
    fresh_contrast = contrast_samples(page)
    assert len(fresh_contrast) >= 8 and all(item["ratio"] >= 4.5 for item in fresh_contrast), fresh_contrast

    focused_primary = False
    for _ in range(16):
        page.keyboard.press("Tab")
        if page.evaluate("document.activeElement?.id === 'create-booking'"):
            focused_primary = True
            break
    assert focused_primary, "Primary booking action is not reachable by keyboard"
    focus_ring = page.locator("#create-booking").evaluate(
        "el => ({style: getComputedStyle(el).outlineStyle, width: parseFloat(getComputedStyle(el).outlineWidth)})"
    )
    assert focus_ring["style"] != "none" and focus_ring["width"] >= 2, focus_ring
    page.screenshot(path=str(OUTPUT / "desktop-fresh.png"), full_page=True)

    # Scenario selection explains the test but never submits a booking.
    for mode_id, label in (
        ("mode-offline", "Save with guest offline"),
        ("mode-lost", "Send with a lost reply"),
        ("mode-normal", "Send confirmation"),
    ):
        page.locator(f"#{mode_id}").check()
        expect(page.locator("#create-booking")).to_contain_text(label)
        assert len(booking_posts(requests)) == 0, f"Selecting {mode_id} created a booking"

    first_id = "R-UI-E2E-001"
    page.locator("#reservation-id").fill(first_id)
    page.locator("#guest-address").fill("primary@example.test")
    page.locator("#create-booking").click()
    expect(page.locator("#sender-status")).to_have_text("Delivery confirmed", timeout=20000)
    expect(page.locator("#guest-receipt")).to_be_visible()
    expect(page.locator("#receipt-reservation")).to_have_text(first_id)
    expect(page.locator("#receipt-guest")).to_have_text("primary@example.test")
    expect(page.locator("#toast")).to_be_visible()
    expect(page.locator("#toast-title")).to_have_text("Confirmation delivered")
    expect(page.locator("#toast-copy")).to_contain_text(first_id)
    assert len(booking_posts(requests)) == 1
    assert session_counts(page) == {"created": "1", "confirmed": "1", "pending": "0"}
    check_row_once(page, first_id)
    receipt_contrast = contrast_samples(page)
    assert len(receipt_contrast) >= 8 and all(item["ratio"] >= 4.5 for item in receipt_contrast), receipt_contrast
    page.screenshot(path=str(OUTPUT / "desktop-confirmed.png"), full_page=True)

    # Polling must not restart or repeat the completion toast's six-second timer.
    page.wait_for_timeout(2500)
    expect(page.locator("#toast")).to_be_visible()
    page.wait_for_timeout(4000)
    expect(page.locator("#toast")).to_be_hidden()
    page.wait_for_timeout(2200)
    expect(page.locator("#toast")).to_be_hidden()

    first_code = page.locator("#receipt-confirmation-code").inner_text()
    assert len(first_code) == 5
    page.locator("#receipt-code").click()
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    expect(page.locator("#toast")).to_be_visible()
    assert page.locator("#toast-title").inner_text() in {"Code copied", "Confirmation code"}
    expect(page.locator("#toast-copy")).to_contain_text(first_code)
    posts_before_lookup_close = len(booking_posts(requests))
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    assert len(booking_posts(requests)) == posts_before_lookup_close == 1

    # New booking's first click prepares a fresh form; it has no server effect.
    expect(page.locator("#create-booking")).to_contain_text("New booking")
    page.locator("#create-booking").click()
    expect(page.locator("#sender-status")).to_have_text("Ready to send.")
    expect(page.locator("#create-booking")).to_contain_text("Send confirmation")
    expect(page.locator("#guest-empty")).to_be_visible()
    expect(page.locator("#reservation-id")).to_be_enabled()
    assert len(booking_posts(requests)) == 1
    assert session_counts(page) == {"created": "1", "confirmed": "1", "pending": "0"}

    # Offline selection is inert; one explicit submit creates one parked row.
    offline_id = "R-UI-E2E-002"
    page.locator("#reservation-id").fill(offline_id)
    page.locator("#guest-address").fill("interrupted@example.test")
    page.locator("#mode-offline").check()
    expect(page.locator("#create-booking")).to_contain_text("Save with guest offline")
    assert len(booking_posts(requests)) == 1
    page.locator("#create-booking").click()
    expect(page.locator("#sender-status")).to_have_text("Saved. Delivery paused.")
    offline_row = activity_row(page, offline_id)
    expect(offline_row).to_have_count(1)
    expect(offline_row.locator("td").nth(2)).to_have_text("Waiting")
    expect(offline_row.locator("td").nth(3)).to_have_text("0")
    expect(offline_row.locator("td").nth(4)).to_have_text("0")
    expect(offline_row.locator("td").nth(5)).to_have_text("Not received yet")
    for selector in ("#reservation-id", "#guest-address"):
        expect(page.locator(selector)).to_be_enabled()
        assert page.locator(selector).evaluate("el => el.readOnly"), selector
    expect(page.locator("#bring-online")).to_be_visible()
    expect(page.locator("#new-session")).to_be_enabled()
    expect(page.locator("#mode-normal")).to_be_disabled()
    assert len(booking_posts(requests)) == 2
    assert session_counts(page) == {"created": "2", "confirmed": "1", "pending": "1"}
    page.wait_for_timeout(4300)
    expect(offline_row.locator("td").nth(3)).to_have_text("0")
    expect(offline_row.locator("td").nth(4)).to_have_text("0")

    # Starting a new local session leaves the parked server record intact.
    api_before_pending_reset = api_totals(page)
    page.locator("#new-session").click()
    expect(page.locator("#toast-title")).to_have_text("New session ready")
    assert session_counts(page) == {"created": "0", "confirmed": "0", "pending": "0"}
    expect(page.locator("#activity-rows tr")).to_have_count(0)
    assert len(booking_posts(requests)) == 2
    assert api_totals(page) == api_before_pending_reset
    page.locator("#toast-close").click()
    page.locator("#scope-history").click()
    offline_row = activity_row(page, offline_id)
    expect(offline_row).to_have_count(1)
    expect(offline_row.locator("td").nth(2)).to_have_text("Waiting")

    # Recover that historical pending delivery in its inspector, without POSTing.
    page.locator(f'#activity-rows tr[data-reservation="{offline_id}"] .review-button').click()
    expect(page.locator("#inspect-dialog")).to_be_visible()
    expect(page.locator("#inspect-title")).to_have_text(offline_id)
    expect(page.locator("#inspect-received").locator("..")).to_contain_text("Waiting")
    expect(page.locator("#inspect-received").locator("../..")).to_have_attribute("data-state", "waiting")
    expect(page.locator("#inspect-confirmation-code")).to_be_hidden()
    expect(page.locator("#inspect-code-empty")).to_be_visible()
    expect(page.locator("#inspect-code-empty")).to_have_text("Not received yet")
    expect(page.locator("#online-toggle")).to_be_enabled()
    expect(page.locator("#online-toggle")).to_have_attribute("aria-checked", "false")
    page.locator("#online-toggle").click()
    expect(offline_row.locator("td").nth(2)).to_have_text("Confirmed", timeout=15000)
    expect(offline_row.locator("td").nth(4)).to_have_text("1")
    expect(offline_row.locator("td").nth(5).locator("button.activity-code")).to_contain_text(
        page.locator("#inspect-confirmation-code").inner_text().split()[0]
    )
    page.locator("#inspect-close").click()
    expect(page.locator("#inspect-dialog")).to_be_hidden()
    assert session_counts(page) == {"created": "0", "confirmed": "0", "pending": "0"}
    assert len(booking_posts(requests)) == 2

    # A new session can now run the lost-reply sample. Selection is still inert.
    page.locator("#scope-session").click()
    expect(page.locator("#activity-rows tr")).to_have_count(0)
    lost_id = "R-UI-E2E-003"
    page.locator("#reservation-id").fill(lost_id)
    page.locator("#guest-address").fill("lost-reply@example.test")
    page.locator("#mode-lost").check()
    expect(page.locator("#create-booking")).to_contain_text("Send with a lost reply")
    assert len(booking_posts(requests)) == 2
    page.locator("#create-booking").click()
    lost_row = activity_row(page, lost_id)
    expect(lost_row).to_have_count(1)
    expect(lost_row.locator("td").nth(2)).to_have_text("Confirmed", timeout=20000)
    attempts = int(lost_row.locator("td").nth(3).inner_text())
    assert attempts >= 2, f"Lost acknowledgement did not cause a retry (attempts={attempts})"
    expect(lost_row.locator("td").nth(4)).to_have_text("1")
    expect(page.locator("#sender-status")).to_have_text("Delivery confirmed")
    expect(page.locator("#create-booking")).to_contain_text("New booking")
    assert len(booking_posts(requests)) == 3
    assert session_counts(page) == {"created": "1", "confirmed": "1", "pending": "0"}
    check_row_once(page, lost_id)

    # History rows expose actual confirmation codes; copy actions don't open search.
    page.locator("#scope-history").click()
    for reservation_id in (first_id, offline_id, lost_id):
        check_row_once(page, reservation_id)
    first_row = activity_row(page, first_id)
    expect(first_row.locator("td").nth(5).locator("button.activity-code")).to_contain_text(first_code)
    first_row.locator("td").nth(5).locator("button.activity-code").click()
    expect(page.locator("#toast")).to_be_visible()
    assert page.locator("#toast-title").inner_text() in {"Code copied", "Confirmation code"}
    expect(page.locator("#toast-copy")).to_contain_text(first_code)
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    assert len(booking_posts(requests)) == 3

    third_code = page.locator("#receipt-confirmation-code").inner_text()
    page.locator("#receipt-code").click()
    expect(page.locator("#toast-copy")).to_contain_text(third_code)
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    assert len(booking_posts(requests)) == 3

    # Review is read-only; its code control copies the first booking's code.
    page.locator(f'#activity-rows tr[data-reservation="{first_id}"] .review-button').click()
    expect(page.locator("#inspect-dialog")).to_be_visible()
    expect(page.locator("#inspect-title")).to_have_text(first_id)
    expect(page.locator("#receipt-reservation")).to_have_text(lost_id)
    expect(page.locator("#reservation-id")).to_have_value(lost_id)
    expect(page.locator("#inspect-confirmation-code")).to_be_visible()
    expect(page.locator("#inspect-confirmation-code")).to_contain_text(first_code)
    page.locator("#inspect-confirmation-code").click()
    expect(page.locator("#toast-copy")).to_contain_text(first_code)
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    assert len(booking_posts(requests)) == 3
    page.locator("#inspect-close").click()

    # Find the first receipt while the third booking is still on the desk.
    expect(page.locator("#receipt-reservation")).to_have_text(lost_id)
    expect(page.locator("#reservation-id")).to_have_value(lost_id)
    posts_before_lookup = len(booking_posts(requests))
    counts_before_lookup = session_counts(page)
    totals_before_lookup = api_totals(page)
    page.locator("#open-lookup").click()
    expect(page.locator("#lookup-dialog")).to_be_visible()
    recent_first = page.locator(".lookup-recent-code").filter(has_text=first_code)
    expect(recent_first).to_have_count(1)
    expect(recent_first).to_contain_text(first_id)
    recent_first.click()
    expect(page.locator("#lookup-dialog")).to_be_hidden()
    expect(page.locator("#lookup-result")).to_be_empty()
    expect(page.locator("#toast-title")).to_have_text("Booking found")
    expect(page.locator("#toast-copy")).to_contain_text(first_id)
    expect(page.locator("#receipt-reservation")).to_have_text(first_id)
    expect(page.locator("#receipt-guest")).to_have_text("primary@example.test")
    expect(page.locator("#receipt-confirmation-code")).to_have_text(first_code)
    expect(page.locator("#reservation-id")).to_have_value(first_id)
    expect(page.locator("#guest-address")).to_have_value("primary@example.test")
    assert len(booking_posts(requests)) == posts_before_lookup == 3
    assert session_counts(page) == counts_before_lookup == {"created": "1", "confirmed": "1", "pending": "0"}
    assert api_totals(page) == totals_before_lookup

    # Editing an acknowledged booking starts a draft; it cannot rewrite the saved record.
    expect(page.locator("#reservation-id")).to_be_enabled()
    expect(page.locator("#guest-address")).to_be_enabled()
    assert not page.locator("#reservation-id").evaluate("el => el.readOnly")
    assert not page.locator("#guest-address").evaluate("el => el.readOnly")
    page.locator("#guest-address").fill("edited-after-ack@example.test")
    expect(page.locator("#guest-address")).to_have_value("edited-after-ack@example.test")
    generated_reference = page.locator("#reservation-id").input_value()
    assert generated_reference != first_id
    page.locator("#reservation-id").fill("R-UI-E2E-EDIT-004")
    expect(page.locator("#reservation-id")).to_have_value("R-UI-E2E-EDIT-004")
    page.locator("#mode-normal").check()
    expect(page.locator("#sender-status")).to_have_text("Ready to send.")
    expect(page.locator("#create-booking")).to_contain_text("Send confirmation")
    expect(page.locator("#guest-empty")).to_be_visible()
    assert len(booking_posts(requests)) == 3
    assert session_counts(page) == counts_before_lookup
    assert first_row.locator("td").nth(0).inner_text() == first_id
    assert first_row.locator("td").nth(1).inner_text() == "primary@example.test"
    original = page.evaluate(
        "id => fetch(`/demo/state?${new URLSearchParams({limit: '1', reservationId: id})}`).then(r => r.json())",
        first_id,
    )
    assert original["bookings"][0]["reservationId"] == first_id
    assert original["bookings"][0]["guest"] == "primary@example.test"
    assert original["bookings"][0]["status"] == "ACKED"

    # The current session survives a reload; the separate saved-history scope has all records.
    page.locator("#scope-session").click()
    api_before_reload = api_totals(page)
    page.reload(wait_until="domcontentloaded")
    expect(page.locator("#system-state")).to_have_text("Connected", timeout=15000)
    expect(page.locator("#activity-rows tr")).to_have_count(1)
    check_row_once(page, lost_id)
    assert session_counts(page) == {"created": "1", "confirmed": "1", "pending": "0"}
    assert len(booking_posts(requests)) == 3

    # Reset only the local counters/scope. Server totals and retained history stay unchanged.
    api_before_new_session = api_totals(page)
    assert api_before_new_session == api_before_reload
    page.locator("#new-session").click()
    expect(page.locator("#toast-title")).to_have_text("New session ready")
    assert session_counts(page) == {"created": "0", "confirmed": "0", "pending": "0"}
    expect(page.locator("#activity-rows tr")).to_have_count(0)
    expect(page.locator("#activity-empty")).to_be_visible()
    assert len(booking_posts(requests)) == 3
    assert api_totals(page) == api_before_reload
    page.locator("#toast-close").click()
    page.locator("#scope-history").click()
    for reservation_id in (first_id, offline_id, lost_id):
        check_row_once(page, reservation_id)
    assert session_counts(page) == {"created": "0", "confirmed": "0", "pending": "0"}

    history_contrast = contrast_samples(page)
    assert all(item["ratio"] >= 4.5 for item in history_contrast), history_contrast
    screenshots = []
    for width, height, name in [(320, 780, "mobile-320.png"), (390, 844, "mobile-390.png"), (1440, 1100, "desktop-final.png")]:
        page.set_viewport_size({"width": width, "height": height})
        page.locator("#create-booking").scroll_into_view_if_needed()
        expect(page.locator("#create-booking")).to_be_visible()
        reachable = page.locator("#create-booking").evaluate(
            "el => { const rect = el.getBoundingClientRect(); return rect.top >= 0 && rect.bottom <= innerHeight; }"
        )
        assert reachable, f"Primary action is not in the viewport at {width}px"
        assert_no_horizontal_overflow(page, width)
        page.screenshot(path=str(OUTPUT / name), full_page=True)
        screenshots.append(name)

    assert not failures, failures
    result = {
        "result": "PASS",
        "checks": [
            "fresh UI session starts at zero despite existing backend history",
            "scenario radio selection does not create bookings",
            "standard delivery creates one booking and one completion toast",
            "completion toast survives polling and expires without repeating",
            "New booking first click prepares; next explicit submit creates once",
            "offline delivery waits at zero attempts until recovered from history inspector",
            "New session resets local counters while pending delivery/history remains server-backed",
            "lost reply retries while guest copy stays at one",
            "review dialog leaves desk unchanged; Show on booking desk is explicit",
            "history/current-session scopes render one row per booking",
            "local session survives reload; new session preserves API totals and history",
            "older confirmation search replaces the selected booking without POST or counter changes",
            "receipt, activity and inspector code buttons expose and copy actual codes without opening search",
            "editing acknowledged booking fields detaches a draft and preserves the server record",
            "320px, 390px and desktop layout without horizontal overflow",
            "primary action is keyboard reachable and sampled text contrast is at least 4.5:1",
            "no native details/summary controls or JavaScript errors",
        ],
        "sessionCountsBeforeFinalReset": {"created": "1", "confirmed": "1", "pending": "0"},
        "apiTotalsUnchangedByNewSession": api_before_reload,
        "bookingPosts": [request["path"] for request in booking_posts(requests)],
        "contrast": {"fresh": fresh_contrast, "receipt": receipt_contrast, "history": history_contrast},
        "screenshots": ["desktop-fresh.png", "desktop-confirmed.png", *screenshots],
    }
    print(json.dumps(result, indent=2))
    context.close()
    browser.close()
