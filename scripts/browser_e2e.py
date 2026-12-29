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


def visible_progress_states(page):
    return page.locator("#delivery-progress li").evaluate_all(
        "items => items.map(item => item.dataset.state)"
    )


def assert_no_horizontal_overflow(page, width):
    overflow = page.evaluate("document.documentElement.scrollWidth > window.innerWidth")
    assert not overflow, f"Horizontal document overflow at {width}px"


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
            '#reservation-id', '#create-booking', '#sender-status',
            '#sender-detail', '#receipt-state', '.guest-empty h2',
            '.guest-empty p', '.receipt h2', '.receipt-subheading',
            '.receipt-data dt', '#receipt-confirmation-code',
            '#try-lost-receipt', '.simulation-controls > summary'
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


with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce")
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.goto(BASE, wait_until="domcontentloaded")

    expect(page.locator("#system-state")).to_have_text("Connected", timeout=15000)
    expect(page.locator("#service-alert")).to_be_hidden()
    expect(page.locator("#booking-form")).to_be_visible()
    expect(page.locator("#guest-empty")).to_be_visible()
    expect(page.locator("#guest-receipt")).to_be_hidden()
    expect(page.locator("#create-booking")).to_be_enabled()
    expect(page.locator("#create-booking")).to_contain_text("Send confirmation")
    expect(page.locator("#try-lost-receipt")).to_be_visible()
    expect(page.locator("#sender-status")).to_have_text("Ready when you are.")
    assert visible_progress_states(page) == ["pending", "pending", "pending"]
    expect(page.locator("#simulation-controls")).not_to_have_attribute("open", "")
    fresh_contrast = contrast_samples(page)
    assert len(fresh_contrast) >= 8 and all(item["ratio"] >= 4.5 for item in fresh_contrast), fresh_contrast

    # Confirm the primary action is reachable with a normal keyboard path.
    focused_primary = False
    for _ in range(12):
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

    # The ordinary online confirmation is the first and clearest action.
    first_id = "R-UI-E2E-001"
    page.locator("#reservation-id").fill(first_id)
    page.locator("#guest-address").fill("primary@example.test")
    page.locator("#create-booking").click()
    expect(page.locator("#sender-status")).to_have_text("Confirmed", timeout=20000)
    expect(page.locator("#guest-receipt")).to_be_visible()
    expect(page.locator("#guest-empty")).to_be_hidden()
    expect(page.locator("#receipt-reservation")).to_have_text(first_id)
    expect(page.locator("#receipt-guest")).to_have_text("primary@example.test")
    expect(page.locator("#booking-message")).to_contain_text(first_id)
    expect(page.locator("#guest-message")).not_to_contain_text("Setting up this delivery")
    assert visible_progress_states(page) == ["done", "done", "done"]
    receipt_contrast = contrast_samples(page)
    assert len(receipt_contrast) >= 8 and all(item["ratio"] >= 4.5 for item in receipt_contrast), receipt_contrast

    details = page.locator("#delivery-details")
    details.locator(":scope > summary").click()
    row = page.locator("#booking-rows tr").filter(has_text=first_id)
    expect(row).to_contain_text("ACKED")
    inbox_details = page.locator(".technical-details")
    inbox_details.locator(":scope > summary").click()
    inbox_entry = page.locator("#inbox-list li").filter(has_text=first_id)
    expect(inbox_entry).to_have_count(1)
    code = page.locator("#receipt-confirmation-code").inner_text()
    assert len(code) == 5, f"Unexpected confirmation code: {code!r}"
    page.locator("#receipt-code").click()
    expect(page.locator("#confirmation-code")).to_have_value(code)
    expect(page.locator("#lookup-result")).to_contain_text(first_id)
    expect(page.locator("#lookup-result")).to_contain_text(code)
    page.screenshot(path=str(OUTPUT / "desktop-confirmed.png"), full_page=True)

    # Return to a clean working view without deleting the saved booking.
    page.locator("#reset-demo-view").click()
    expect(page.locator("#guest-empty")).to_be_visible()
    expect(page.locator("#guest-receipt")).to_be_hidden()
    assert visible_progress_states(page) == ["pending", "pending", "pending"]
    expect(page.locator("#recent-list")).to_contain_text(first_id)

    # Explicit secondary scenario: offline parking followed by a lost ACK.
    second_id = "R-UI-E2E-002"
    page.locator("#reservation-id").fill(second_id)
    page.locator("#guest-address").fill("interrupted@example.test")
    page.locator("#try-lost-receipt").click()
    expect(page.locator("#booking-message")).to_contain_text("Booking saved")
    expect(page.locator("#next-action")).to_be_visible()
    expect(page.locator("#guest-receipt")).to_be_hidden()
    assert visible_progress_states(page) == ["done", "current", "pending"]

    details.locator(":scope > summary").click() if not details.evaluate("el => el.open") else None
    row = page.locator("#booking-rows tr").filter(has_text=second_id)
    expect(row).to_contain_text("PENDING")
    expect(row.locator("td").nth(3)).to_have_text("0")
    controls = page.locator("#simulation-controls")
    controls.locator(":scope > summary").click()
    expect(page.locator("#metric-guest")).to_contain_text("offline")
    expect(page.locator("#online-toggle")).to_have_attribute("aria-checked", "false")
    expect(page.locator("#drop-ack")).to_have_attribute("aria-pressed", "true")
    page.wait_for_timeout(4300)
    expect(row.locator("td").nth(3)).to_have_text("0")

    page.locator("#bring-online").click()
    expect(page.locator("#metric-guest")).to_contain_text("online")
    inbox_entry = page.locator("#inbox-list li").filter(has_text=second_id)
    expect(inbox_entry).to_have_count(1, timeout=15000)
    expect(row).to_contain_text("ACKED", timeout=15000)
    attempts = int(row.locator("td").nth(3).inner_text())
    assert attempts >= 2, f"Lost acknowledgement did not cause a retry (attempts={attempts})"
    expect(page.locator("#guest-message")).not_to_contain_text("Setting up this delivery")
    assert visible_progress_states(page) == ["done", "done", "done"]

    # Test the smallest phone width as well as a common phone and desktop.
    page.locator("#reset-demo-view").click()
    fresh_contrast = contrast_samples(page)
    assert all(item["ratio"] >= 4.5 for item in fresh_contrast), fresh_contrast
    contrast = {"fresh": fresh_contrast, "receipt": receipt_contrast}
    screenshots = []
    for width, height, name in [(320, 780, "mobile-320.png"), (390, 844, "mobile-390.png"), (1440, 1100, "desktop-final.png")]:
        page.set_viewport_size({"width": width, "height": height})
        page.locator("#create-booking").scroll_into_view_if_needed()
        expect(page.locator("#create-booking")).to_be_visible()
        reachable = page.locator("#create-booking").evaluate(
            "el => { const r = el.getBoundingClientRect(); return r.top >= 0 && r.bottom <= innerHeight; }"
        )
        assert reachable, f"Primary action is not in the viewport at {width}px"
        assert_no_horizontal_overflow(page, width)
        page.screenshot(path=str(OUTPUT / name), full_page=True)
        screenshots.append(name)

    assert not failures, failures
    browser.close()
    print(
        json.dumps(
            {
                "result": "PASS",
                "checks": [
                    "fresh view leads with online primary action",
                    "keyboard can reach primary action",
                    "saved, received and confirmed progress",
                    "guest receipt and confirmation-code lookup",
                    "offline delivery holds at zero attempts",
                    "lost ACK retries while preserving one inbox item",
                    "reset clears focus without deleting history",
                    "service alert hidden while connected",
                    "320px, 390px and desktop layout without horizontal overflow",
                    "primary action visible in each viewport",
                    "core text contrast at least 4.5:1",
                    "no stale setup status or JavaScript errors",
                ],
                "contrast": contrast,
                "screenshots": ["desktop-fresh.png", "desktop-confirmed.png", *screenshots],
            }
        )
    )
