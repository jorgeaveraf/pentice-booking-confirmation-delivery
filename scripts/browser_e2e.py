"""Real Chromium UI workflow against the running Docker stack."""

import json
import os
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

BASE = os.getenv("BASE_URL", "http://127.0.0.1:8000")
OUTPUT = Path(os.getenv("SCREENSHOT_DIR", "artifacts"))
OUTPUT.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce")
    failures = []
    page.on("pageerror", lambda error: failures.append(str(error)))
    page.goto(BASE)
    expect(page.locator("#system-state")).to_contain_text("Connected", timeout=15000)
    # Only the isolated E2E project is modified by this script.
    page.locator("#try-lost-receipt").click()
    expect(page.locator("#next-action")).to_be_visible()
    expect(page.locator("#metric-guest")).to_contain_text("offline")
    expect(page.locator("#receipt-code-wrap")).to_be_hidden()
    page.locator("#bring-online").click()
    expect(page.locator("#sender-status")).to_have_text("Confirmed", timeout=20000)
    page.locator("#receipt-code").click()
    expect(page.locator("#lookup-result")).to_contain_text("R-DEMO-001")
    if page.locator("#online-toggle").get_attribute("aria-checked") == "true":
        page.locator("#online-toggle").click()
    expect(page.locator("#metric-guest")).to_contain_text("offline")
    identity = "R-UI-E2E"
    page.locator("#reservation-id").fill(identity)
    page.locator("#create-booking").click()
    expect(page.locator("#booking-message")).to_contain_text(identity)
    page.locator("#delivery-details > summary").click()
    row = page.locator("#booking-rows tr").filter(has_text=identity)
    expect(row).to_contain_text("PENDING")
    expect(row.locator("td").nth(3)).to_have_text("0")
    page.wait_for_timeout(4300)
    expect(row.locator("td").nth(3)).to_have_text("0")
    page.locator("#drop-ack").click()
    expect(page.locator("#drop-ack")).to_have_attribute("aria-pressed", "true")
    page.locator("#online-toggle").click()
    inbox = page.locator("#inbox-list li").filter(has_text=identity)
    expect(inbox).to_have_count(1, timeout=15000)
    expect(row).to_contain_text("ACKED", timeout=15000)
    code = page.locator("#receipt-confirmation-code").inner_text()
    page.locator("#receipt-code").click()
    expect(page.locator("#confirmation-code")).to_have_value(code)
    expect(page.locator("#lookup-result")).to_contain_text(identity)
    expect(page.locator("#sender-status")).to_have_text("Confirmed")
    page.locator("#delivery-details > summary").click()
    page.screenshot(path=str(OUTPUT / "desktop.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Desktop overflow"
    page.set_viewport_size({"width": 390, "height": 844})
    page.screenshot(path=str(OUTPUT / "mobile.png"), full_page=True)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), "Mobile overflow"
    assert not failures, failures
    # Browser-rendered text/background contrast for core form controls and body copy.
    contrast = page.evaluate("""() => {
      function rgb(s) { return s.match(/[\\d.]+/g).slice(0,3).map(Number); }
      function lum(c) { return c.map(x=>{x/=255;return x<=.04045?x/12.92:((x+.055)/1.055)**2.4})
        .reduce((sum,v,i)=>sum+v*[.2126,.7152,.0722][i],0); }
      return ['#reservation-id','#create-booking','.desk-note'].map(selector=>{
        const s=getComputedStyle(document.querySelector(selector));
        const fg=lum(rgb(s.color));
        let el=document.querySelector(selector), bg;
        while(el) {const c=getComputedStyle(el).backgroundColor;
          if(c!=='rgba(0, 0, 0, 0)'&&c!=='transparent') {bg=c;break;} el=el.parentElement;}
        const back=lum(rgb(bg||'rgb(23,25,23)'));
        return {selector,ratio:(Math.max(fg,back)+.05)/(Math.min(fg,back)+.05)};
      });
    }""")
    assert all(item["ratio"] >= 4.5 for item in contrast), contrast
    browser.close()
    print(
        json.dumps(
            {
                "result": "PASS",
                "checks": [
                    "offline creation",
                    "lost ACK",
                    "one inbox item",
                    "ACK stops retries",
                    "lookup",
                    "desktop/mobile layout",
                    "core text contrast",
                    "no JS errors",
                ],
                "contrast": contrast,
            }
        )
    )
