"""Reproduce and guard against a warmed browser retaining stale Pentice assets.

The test starts a same-origin local proxy in front of an already running,
isolated Docker backend. It first removes the current asset query strings and
serves the historical dark CSS/JS with a deliberately long freshness lifetime.
The ordinary page reload then receives versioned URLs from the current app.

No Playwright routing is used: route interception can bypass Chromium's HTTP
cache, which is the behavior this regression exists to exercise.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import parse_qs, urlsplit
from urllib.request import Request, urlopen

from playwright.sync_api import expect, sync_playwright

ROOT = Path(__file__).resolve().parents[1]
BACKEND = os.getenv("CACHE_BACKEND_URL", "http://127.0.0.1:18108").rstrip("/")
BACKEND_PARTS = urlsplit(BACKEND)
if BACKEND_PARTS.scheme != "http" or not BACKEND_PARTS.hostname or not BACKEND_PARTS.port:
    raise SystemExit("CACHE_BACKEND_URL must be an explicit http://host:port isolated backend URL.")
if BACKEND_PARTS.port == 8000:
    raise SystemExit("Refusing port 8000; this regression must only target the isolated Docker backend.")

ARTIFACTS = Path(os.getenv("CACHE_ARTIFACT_DIR", "artifacts"))
ARTIFACTS.mkdir(parents=True, exist_ok=True)


def historical_asset(path: str) -> bytes:
    return subprocess.run(
        ["git", "show", f"f50af29:app/static/{path}"],
        cwd=ROOT,
        check=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    ).stdout


LEGACY_ASSETS = {
    "/static/style.css": historical_asset("style.css"),
    "/static/app.js": historical_asset("app.js"),
}


class CacheProxy(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, backend: str):
        self.backend = backend
        self.legacy_mode = True
        self.counts = {
            "old_unversioned": {path: 0 for path in LEGACY_ASSETS},
            "versioned_current": {path: 0 for path in LEGACY_ASSETS},
            "forwarded_posts": {},
        }
        super().__init__(("127.0.0.1", 0), CacheProxyHandler)


class CacheProxyHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    @property
    def proxy(self) -> CacheProxy:
        return self.server  # type: ignore[return-value]

    def log_message(self, _format: str, *_args: object) -> None:
        return

    def do_GET(self) -> None:
        parts = urlsplit(self.path)
        if parts.path == "/" and not parts.query:
            status, headers, body = self.forward_to_backend("GET")
            if status == 200 and self.proxy.legacy_mode:
                html = body.decode("utf-8")
                html = re.sub(
                    r"(/static/(?:style\.css|app\.js))\?v=[^\"']+",
                    r"\1",
                    html,
                )
                body = html.encode("utf-8")
            headers = [(name, value) for name, value in headers if name.lower() != "cache-control"]
            headers.append(("Cache-Control", "no-store"))
            headers.append(("X-Pentice-Test-HTML", "legacy-assets" if self.proxy.legacy_mode else "current"))
            self.send_bytes(status, headers, body)
            return

        if parts.path in LEGACY_ASSETS and not parts.query and self.proxy.legacy_mode:
            self.proxy.counts["old_unversioned"][parts.path] += 1
            content_type = "text/css; charset=utf-8" if parts.path.endswith(".css") else "text/javascript; charset=utf-8"
            self.send_bytes(
                200,
                [
                    ("Content-Type", content_type),
                    ("Cache-Control", "public, max-age=3600"),
                    ("X-Pentice-Test-Asset", "legacy"),
                ],
                LEGACY_ASSETS[parts.path],
            )
            return

        if parts.path in LEGACY_ASSETS and "v" in parse_qs(parts.query):
            self.proxy.counts["versioned_current"][parts.path] += 1
        status, headers, body = self.forward_to_backend("GET")
        self.send_bytes(status, headers, body)

    def do_POST(self) -> None:
        self.proxy.counts["forwarded_posts"][urlsplit(self.path).path] = (
            self.proxy.counts["forwarded_posts"].get(urlsplit(self.path).path, 0) + 1
        )
        status, headers, body = self.forward_to_backend("POST")
        self.send_bytes(status, headers, body)

    def do_PATCH(self) -> None:
        status, headers, body = self.forward_to_backend("PATCH")
        self.send_bytes(status, headers, body)

    def forward_to_backend(self, method: str) -> tuple[int, list[tuple[str, str]], bytes]:
        body = None
        if method in {"POST", "PATCH"}:
            body = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        headers = {"Accept": self.headers.get("Accept", "*/*")}
        content_type = self.headers.get("Content-Type")
        if content_type:
            headers["Content-Type"] = content_type
        request = Request(f"{self.proxy.backend}{self.path}", data=body, headers=headers, method=method)
        try:
            with urlopen(request, timeout=15) as response:
                response_body = response.read()
                response_headers = [
                    (name, value)
                    for name, value in response.headers.items()
                    if name.lower() in {"content-type", "cache-control", "etag", "last-modified", "expires", "location"}
                ]
                return response.status, response_headers, response_body
        except HTTPError as error:
            response_body = error.read()
            response_headers = [
                (name, value)
                for name, value in error.headers.items()
                if name.lower() in {"content-type", "cache-control", "etag", "last-modified", "expires", "location"}
            ]
            return error.code, response_headers, response_body
        except (TimeoutError, URLError) as error:
            payload = json.dumps({"detail": f"Isolated backend unavailable: {error}"}).encode()
            return 502, [("Content-Type", "application/json")], payload

    def send_bytes(self, status: int, headers: list[tuple[str, str]], body: bytes) -> None:
        self.send_response(status)
        seen_length = False
        for name, value in headers:
            if name.lower() == "content-length":
                seen_length = True
            if name.lower() not in {"connection", "transfer-encoding"}:
                self.send_header(name, value)
        if not seen_length:
            self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)


def read_backend_state(reservation_id: str) -> dict:
    from urllib.parse import urlencode

    query = urlencode({"limit": "10", "reservationId": reservation_id})
    with urlopen(f"{BACKEND}/demo/state?{query}", timeout=10) as response:
        return json.loads(response.read())


proxy = CacheProxy(BACKEND)
thread = threading.Thread(target=proxy.serve_forever, name="pentice-cache-regression-proxy", daemon=True)
thread.start()
proxy_url = f"http://127.0.0.1:{proxy.server_port}/"

try:
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context = browser.new_context(viewport={"width": 1440, "height": 1100}, reduced_motion="reduce")
        page = context.new_page()
        page_errors: list[str] = []
        page.on("pageerror", lambda error: page_errors.append(str(error)))

        page.goto(proxy_url, wait_until="domcontentloaded")
        expect(page.locator("#system-state")).to_contain_text("Connected", timeout=15000)
        expect(page.locator("body")).to_have_css("background-color", "rgb(32, 37, 34)")
        page.screenshot(path=str(ARTIFACTS / "cache-upgrade-before.png"), full_page=True)
        before = {
            "bodyBackground": page.locator("body").evaluate("element => getComputedStyle(element).backgroundColor"),
            "styleHref": page.locator('link[rel="stylesheet"]').get_attribute("href"),
            "scriptSrc": page.locator('script[src*="app.js"]').get_attribute("src"),
            "oldAssetRequests": dict(proxy.counts["old_unversioned"]),
        }
        assert before["oldAssetRequests"] == {path: 1 for path in LEGACY_ASSETS}, before
        assert before["styleHref"] == "/static/style.css", before
        assert before["scriptSrc"] == "/static/app.js", before

        # Retain the same Chromium context and prove that both long-lived old
        # assets are cached before changing server behavior. With legacy mode
        # off, the only way to see the legacy marker is a browser cache hit.
        proxy.legacy_mode = False
        cache_proof = page.evaluate(
            """async () => Promise.all(['/static/style.css', '/static/app.js'].map(async url => {
              const response = await fetch(url);
              return {url, status: response.status, source: response.headers.get('X-Pentice-Test-Asset')};
            }))"""
        )
        assert all(item["status"] == 200 and item["source"] == "legacy" for item in cache_proof), cache_proof
        assert proxy.counts["old_unversioned"] == {path: 1 for path in LEGACY_ASSETS}, proxy.counts

        # Only the proxy's server behavior changes; this is a normal page
        # reload, not a hard reload or cache-clearing action.
        page.reload(wait_until="domcontentloaded")

        expect(page.locator("#system-state")).to_have_text("Connected", timeout=15000)
        expect(page.locator("body")).to_have_css("background-color", "rgb(244, 241, 233)")
        expect(page.locator("#create-booking")).to_be_enabled()
        expect(page.locator("#create-booking").locator(":scope > span")).to_have_count(2)
        style_href = page.locator('link[rel="stylesheet"]').get_attribute("href") or ""
        script_src = page.locator('script[src*="app.js"]').get_attribute("src") or ""
        assert style_href.startswith("/static/style.css?") and "v=" in style_href, style_href
        assert script_src.startswith("/static/app.js?") and "v=" in script_src, script_src
        current_resources = page.evaluate(
            """() => performance.getEntriesByType('resource')
              .map(entry => new URL(entry.name).pathname + new URL(entry.name).search)
              .filter(name => name.includes('/static/style.css') || name.includes('/static/app.js'))"""
        )
        assert any("style.css?v=" in item for item in current_resources), current_resources
        assert any("app.js?v=" in item for item in current_resources), current_resources
        assert not any(item in {"/static/style.css", "/static/app.js"} for item in current_resources), current_resources
        expect(page.locator("#sender-status")).to_have_text("Ready when you are.")

        reservation_id = f"R-CACHE-{uuid.uuid4().hex[:12].upper()}"
        page.locator("#reservation-id").fill(reservation_id)
        page.locator("#guest-address").fill("cache-regression@example.test")
        page.locator("#create-booking").click()
        expect(page.locator("#sender-status")).to_have_text("Confirmed", timeout=20000)
        expect(page.locator("#guest-receipt")).to_be_visible()
        expect(page.locator("#receipt-reservation")).to_have_text(reservation_id)
        page.screenshot(path=str(ARTIFACTS / "cache-upgrade-after.png"), full_page=True)

        state = read_backend_state(reservation_id)
        assert len(state.get("bookings", [])) == 1, state
        assert state["bookings"][0]["reservationId"] == reservation_id, state
        assert state["bookings"][0]["status"] == "ACKED", state["bookings"][0]
        assert state["guest"]["inbox"][0]["reservationId"] == reservation_id, state["guest"]
        assert proxy.counts["forwarded_posts"].get("/bookings", 0) == 1, proxy.counts
        assert proxy.counts["versioned_current"] == {path: 1 for path in LEGACY_ASSETS}, proxy.counts
        assert not page_errors, page_errors

        result = {
            "result": "PASS",
            "scenario": "simulated legacy browser cache upgraded through an ordinary reload",
            "backend": BACKEND,
            "before": before,
            "warmCacheProof": cache_proof,
            "after": {
                "bodyBackground": page.locator("body").evaluate("element => getComputedStyle(element).backgroundColor"),
                "styleHref": style_href,
                "scriptSrc": script_src,
                "currentResources": current_resources,
                "systemState": page.locator("#system-state").inner_text(),
                "reservationId": reservation_id,
                "backendStatus": state["bookings"][0]["status"],
                "guestInboxReservationId": state["guest"]["inbox"][0]["reservationId"],
            },
            "requestCounts": proxy.counts,
            "screenshots": ["cache-upgrade-before.png", "cache-upgrade-after.png"],
            "evidence_scope": "Historical assets came from git show f50af29; updated HTML/assets and booking came from the running isolated Docker backend.",
        }
        (ARTIFACTS / "cache-upgrade-result.json").write_text(json.dumps(result, indent=2) + "\n")
        print(json.dumps(result, indent=2))
        context.close()
        browser.close()
finally:
    proxy.shutdown()
    proxy.server_close()
    thread.join(timeout=2)
