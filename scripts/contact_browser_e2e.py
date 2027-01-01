"""Real browser interaction for changing a pending contact/channel."""

import json
import os
from pathlib import Path

import httpx
from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
OUTPUT = Path(os.getenv("SCREENSHOT_DIR", "artifacts"))
OUTPUT.mkdir(parents=True, exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1100})
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(BASE, wait_until="domcontentloaded")
    expect(page.locator("#system-state")).to_have_text("Connected", timeout=15000)
    page.locator("#reservation-id").fill("R-CONTACT-UI")
    page.locator("#delivery-channel").select_option("EMAIL")
    page.locator("#guest-address").fill("old-ui@example.test")
    page.locator("#mode-offline").check()
    page.locator("#create-booking").click()
    expect(page.locator("#edit-contact")).to_be_visible()
    page.locator("#edit-contact").click()
    page.locator("#contact-channel").select_option("SMS")
    page.locator("#contact-address").fill("+15555550128")
    page.locator("#save-contact").click()
    expect(page.locator("#contact-form")).to_be_hidden()
    expect(page.locator("#guest-address")).to_have_value("+15555550128")
    expect(page.locator("#delivery-channel")).to_have_value("SMS")
    page.locator("#bring-online").click()
    expect(page.locator("#sender-status")).to_have_text("Delivery confirmed", timeout=20000)
    expect(page.locator("#receipt-guest")).to_have_text("SMS · +15555550128")
    expect(page.locator("#edit-contact")).to_be_hidden()
    with httpx.Client(base_url=BASE) as client:
        state = client.get(
            "/demo/state", params={"reservationId": "R-CONTACT-UI", "matchReceipts": "true"}
        ).json()
        assert len(state["guest"]["inbox"]) == 1
        assert state["guest"]["inbox"][0]["guest"] == "+15555550128"
        assert state["bookings"][0]["contactVersion"] == 2
        assert state["bookings"][0]["status"] == "ACKED"
    page.screenshot(path=str(OUTPUT / "contact-change.png"), full_page=True)
    for width in (390, 320):
        page.set_viewport_size({"width": width, "height": 844})
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    assert not errors
    print(
        json.dumps(
            {
                "result": "PASS",
                "flow": "Email → pending contact edit → SMS only",
                "copies": 1,
                "contactVersion": 2,
                "widths": [1440, 390, 320],
                "javascriptErrors": errors,
            }
        )
    )
    browser.close()
