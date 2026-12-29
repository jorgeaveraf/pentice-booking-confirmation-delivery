"""Host-side Chromium test of an actual isolated Docker service outage."""

import json
import os
import subprocess
import time
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

project = os.getenv("UI_TEST_PROJECT", "pentice-ui-review")
port = os.getenv("UI_TEST_PORT", "18108")
command = ["docker", "compose", "-p", project]
env = {**os.environ, "PORT": port}
Path("artifacts").mkdir(exist_ok=True)
with sync_playwright() as p:
    browser = p.chromium.launch(headless=True)
    page = browser.new_page(viewport={"width": 1440, "height": 1050})
    page.goto(f"http://localhost:{port}")
    expect(page.locator("#system-state")).to_contain_text("Connected")
    page.locator("#guest-address").fill("draft@example.test")
    attempts = []
    page.on(
        "request",
        lambda request: (
            attempts.append(time.monotonic()) if "/demo/state?" in request.url else None
        ),
    )
    subprocess.run(command + ["stop", "booking"], env=env, check=True, stdout=subprocess.DEVNULL)
    stopped = time.monotonic()
    expect(page.locator("#system-state")).to_contain_text("offline", timeout=10000)
    expect(page.locator("#service-alert")).to_be_visible()
    expect(page.locator("#create-booking")).to_be_disabled()
    expect(page.locator("#online-toggle")).to_be_disabled()
    page.wait_for_timeout(6500)
    failed_polls = [stamp for stamp in attempts if stamp >= stopped]
    assert len(failed_polls) <= 4, failed_polls
    assert page.locator("#guest-address").input_value() == "draft@example.test"
    subprocess.run(
        command + ["up", "-d", "--wait", "booking"], env=env, check=True, stdout=subprocess.DEVNULL
    )
    expect(page.locator("#system-state")).to_contain_text("Connected", timeout=25000)
    expect(page.locator("#service-alert")).to_be_hidden()
    expect(page.locator("#create-booking")).to_be_enabled()
    assert page.locator("#guest-address").input_value() == "draft@example.test"
    page.screenshot(path="artifacts/ui-reconnected.png", full_page=True)
    browser.close()
    result = {
        "result": "PASS",
        "actual_docker_backend_stop_restart": True,
        "poll_attempts_during_6_5_second_outage": len(failed_polls),
        "actions_disabled_while_disconnected": True,
        "draft_preserved": True,
        "automatic_reconnection": True,
    }
    Path("artifacts/ui-connection-result.json").write_text(json.dumps(result, indent=2) + "\n")
    print(json.dumps(result))
